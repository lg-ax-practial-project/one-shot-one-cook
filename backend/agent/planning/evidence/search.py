"""Stored official URLs first, Search only after absent/insufficient document evidence."""
from copy import deepcopy
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
from urllib.parse import parse_qsl, urlsplit, urlunsplit

from ..runtime import ExternalFailure, cache_key


class URLPolicy:
    def __init__(self, domains=None, resolver=None):
        config = json.loads(Path(__file__).with_name("domains.json").read_text(encoding="utf-8"))
        self.domains = domains if domains is not None else config["official_domains"] + config["manufacturer_domains"]
        self.resolver = resolver or socket.getaddrinfo

    def canonical(self, url, *, upgrade_http=False):
        if not isinstance(url, str) or re.search(r"[\s\\\x00-\x1f]", url) or len(url) > 2048:
            raise ExternalFailure("URL_REJECTED")
        try:
            parsed = urlsplit(url)
            host = (parsed.hostname or "").lower().encode("idna").decode()
            if parsed.username or parsed.password or not host or parsed.port not in {None, 443}:
                raise ValueError()
            scheme = "https" if upgrade_http and parsed.scheme == "http" else parsed.scheme
            if scheme != "https" or not any(host == domain or host.endswith("." + domain) for domain in self.domains):
                raise ValueError()
            if re.fullmatch(r"[a-z0-9.-]+", host) is None or any(key.lower() in {"token", "key", "api_key", "apikey", "password", "authorization", "signature"} for key, _ in parse_qsl(parsed.query)):
                raise ValueError()
            try:
                ipaddress.ip_address(host)
                raise ValueError()
            except ValueError:
                if re.fullmatch(r"[\d.]+", host) or ":" in host:
                    raise ValueError()
            return urlunsplit(("https", host, parsed.path or "/", parsed.query, ""))
        except (ValueError, UnicodeError):
            raise ExternalFailure("URL_REJECTED") from None

    def check_public_dns(self, url):
        host = urlsplit(self.canonical(url)).hostname
        try:
            addresses = self.resolver(host, 443, type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
                raise ExternalFailure("URL_PRIVATE_ADDRESS")
        except OSError:
            raise ExternalFailure("URL_DNS_FAILED") from None


def stored_urls(raw, policy):
    source = raw.get("source", {})
    keys = sorted(key for key in source if key.startswith("src_manual_"))
    keys += ["manual_power", "model_url", "src_homepage", "homepage"]
    result, seen = [], set()
    for key in keys:
        for original in re.findall(r"https?://[^\s<>\"'()]+", str(source.get(key, ""))):
            original = original.rstrip(".,;，。")
            try:
                canonical = policy.canonical(original, upgrade_http=True)
            except ExternalFailure:
                continue
            if canonical not in seen:
                seen.add(canonical)
                result.append({"url": canonical, "original_url": original, "source_field": key,
                               "model_code": raw["model_code"], "representative_model": source.get("representative_model")})
    return result


class TavilyProvider:
    def __init__(self, policy=None, client=None):
        self.policy, self.client = policy or URLPolicy(), client

    def ready(self):
        if self.client is None and not os.getenv("TAVILY_API_KEY"):
            raise ExternalFailure("TAVILY_KEY_MISSING")

    def get_client(self):
        self.ready()
        if self.client is None:
            from requests import Session
            from requests.adapters import HTTPAdapter
            from tavily import TavilyClient
            session = Session()
            session.mount("https://", HTTPAdapter(max_retries=0))
            self.client = TavilyClient(api_key=os.environ["TAVILY_API_KEY"], session=session)
        return self.client

    def safe(self, function):
        try:
            return function()
        except ExternalFailure:
            raise
        except Exception as exc:
            name = type(exc).__name__.lower()
            if "timeout" in name or "connection" in name:
                raise ExternalFailure("TAVILY_TIMEOUT_OR_CONNECTION", transient=True) from None
            if "invalidapikey" in name or "unauthorized" in name:
                raise ExternalFailure("TAVILY_AUTHENTICATION") from None
            raise ExternalFailure("TAVILY_REQUEST_FAILED") from None

    def search(self, query, timeout):
        return self.safe(lambda: self.get_client().search(query=query, search_depth="basic", max_results=3,
                          include_domains=self.policy.domains, include_domains_mode="restrict", include_answer=False,
                          include_raw_content=False, exact_match=True, timeout=timeout))

    def extract(self, urls, timeout):
        for url in urls:
            self.policy.check_public_dns(url)
        return self.safe(lambda: self.get_client().extract(urls=urls, extract_depth="basic", format="markdown",
                                                          timeout=min(60, max(1, timeout))))

    def prepare_urls(self, urls):
        for url in urls:
            self.policy.check_public_dns(url)


def query_for(model, missing, context=None):
    if re.fullmatch(r"[A-Za-z0-9_-]{1,50}", model) is None:
        raise ExternalFailure("SEARCH_MODEL_INVALID")
    concepts = " ".join(sorted(set(missing)))[:180]
    terms = []
    if context:
        for field in ["food_type", "manufacturer", "product_name", "source_mode", "food_state", "weight_g"]:
            value = str(context.get(field, ""))
            if value and len(value) <= 80 and re.fullmatch(r"[A-Za-z0-9가-힣 ._-]+", value) and not re.search(r"(?:sk-|tvly-|[A-Fa-f0-9]{24,})", value):
                terms.append(value + ("g" if field == "weight_g" else ""))
    return f'LG "{model}" 공식 사용설명서 온도 시간 출력 설정 간격 {" ".join(terms)} {concepts}'.strip()


def retrieve_documents(raw_specs, runtime, missing, *, fallback=False, policy=None, context=None):
    policy = policy or getattr(runtime.web, "policy", None) or URLPolicy()
    provider = runtime.web
    if provider is None:
        raise ExternalFailure("TAVILY_DISABLED")
    provider.ready()
    events, candidates = [], []
    seen = runtime.cache.setdefault("document_urls", set())
    body_cache = runtime.cache.setdefault("document_bodies", {})
    if not fallback:
        sources = [stored_urls(raw, policy) for raw in raw_specs]
        # Cover models first, then their stored model/product pages before Search.
        # At most two stored URLs per model leaves one document slot for fallback.
        for index in range(2):
            for urls in sources:
                if len(urls) > index:
                    candidates.append(urls[index])
        events.append({"action": "stored_urls_first", "urls": deepcopy(candidates)})
    else:
        if runtime.counts["documents"] >= runtime.limits.documents:
            return [], [{"action": "search_skipped_document_budget"}]
        for raw in raw_specs[:runtime.limits.search_calls]:
            query = query_for(raw["model_code"], missing, context)
            try:
                response = runtime.call("search", cache_key(query, policy.domains), lambda timeout: provider.search(query, timeout))
                search_event = {"action": "search", "reason": "stored_document_missing_or_insufficient", "query": query, "urls": []}
                events.append(search_event)
                for result in response.get("results", [])[:3]:
                    try:
                        url = policy.canonical(result.get("url"))
                        title_and_snippet = " ".join([str(result.get("title", "")), str(result.get("content", "")), url])
                        if re.search(r"(?<![A-Z0-9_-])" + re.escape(raw["model_code"].upper()) + r"(?![A-Z0-9_-])", title_and_snippet.upper()) is None:
                            events.append({"action": "search_model_mismatch", "url": url})
                            continue
                        search_event["urls"].append(url)
                        candidates.append({"url": url, "model_code": raw["model_code"], "source_field": "tavily_search"})
                    except ExternalFailure:
                        events.append({"action": "url_rejected", "reason": "URL_REJECTED"})
            except ExternalFailure as exc:
                events.append({"action": "search_failed", "code": exc.code})
    available = max(0, runtime.limits.documents - runtime.counts["documents"])
    selected = []
    cached = []
    for item in candidates:
        if item["url"] in body_cache and not any(doc["url"] == item["url"] for doc in cached):
            cached.append({**body_cache[item["url"]], **item})
        if item["url"] not in seen and len(selected) < available:
            seen.add(item["url"])
            selected.append(item)
    if not selected:
        return cached, events
    try:
        if hasattr(provider, "prepare_urls"):
            provider.prepare_urls([item["url"] for item in selected])
        response = runtime.call("extract", cache_key([item["url"] for item in selected]),
                                lambda timeout: provider.extract([item["url"] for item in selected], timeout), documents=len(selected))
    except ExternalFailure as exc:
        return cached, events + [{"action": "extract_failed", "code": exc.code}]
    documents = []
    selected_map = {item["url"]: item for item in selected}
    for result in response.get("results", []):
        try:
            url = policy.canonical(result.get("url"))
            if url not in selected_map or not isinstance(result.get("raw_content"), str) or not result["raw_content"].strip():
                continue
            documents.append({**selected_map[url], "body": result["raw_content"][:12000], "body_available": True,
                              "verification": "retrieved_unverified"})
            body_cache[url] = documents[-1]
        except ExternalFailure:
            events.append({"action": "extract_url_rejected"})
    events.append({"action": "extract", "requested_urls": list(selected_map), "body_count": len(documents),
                   "failed_count": len(response.get("failed_results", []))})
    return cached + documents, events
