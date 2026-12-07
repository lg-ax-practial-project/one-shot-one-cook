"""Bounded YouTube Data API search; all network calls are explicit and counted."""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from time import monotonic, time

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator


class VideoError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class SearchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    language: str = "ko"
    region: str = "KR"
    max_results: int = Field(default=15, ge=10, le=15)
    min_seconds: int = Field(default=120, ge=1)
    max_seconds: int = Field(default=1200, ge=1)
    ttl_seconds: int = Field(default=86400, ge=1)
    excluded_terms: tuple[str, ...] = ("먹방", "mukbang", "asmr", "리뷰", "review", "모음", "compilation")
    cooking_terms: tuple[str, ...] = ("만드는", "만들기", "레시피", "요리", "recipe", "cook")


class VideoCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    video_id: str = Field(pattern=r"^[A-Za-z0-9_-]{11}$")
    url: str
    title: str
    channel: str
    description: str
    view_count: int = Field(ge=0)
    like_count: int = Field(default=0, ge=0)
    duration_sec: int = Field(gt=0)
    embeddable: bool
    menu_match: bool
    selection_reason: str
    fetched_at: str
    rank: int = Field(ge=1)

    @model_validator(mode="after")
    def canonical_url(self):
        if self.url != "https://www.youtube.com/watch?v=" + self.video_id:
            raise ValueError("video URL and ID mismatch")
        return self


def duration_seconds(value):
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    return sum(int(x or 0) * scale for x, scale in zip(match.groups(), (3600, 60, 1))) if match else 0


def video_id_from_url(value):
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError:
        raise VideoError("INVALID_VIDEO_URL") from None
    if parsed.scheme != "https" or parsed.username or parsed.password or port:
        raise VideoError("INVALID_VIDEO_URL")
    host = (parsed.hostname or "").lower()
    candidate = (parsed.path.strip("/") if host == "youtu.be" else
                 parse_qs(parsed.query).get("v", [""])[0] if host in {"youtube.com", "www.youtube.com", "m.youtube.com"} and parsed.path == "/watch" else "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
        raise VideoError("INVALID_VIDEO_URL")
    return candidate


def normalized(value):
    return re.sub(r"[\W_]+", "", value).casefold()


class YouTubeClient:
    def __init__(self, *, client=None, api_key=None, timeout=20):
        self.client = client
        self.api_key = api_key if api_key is not None else os.getenv("YOUTUBE_API_KEY", "")
        self.timeout = timeout
        self.counts = {"search_calls": 0, "details_calls": 0}

    def get(self, operation, params, *, timeout=None):
        if not self.api_key:
            raise VideoError("YOUTUBE_NOT_CONFIGURED")
        counter = "search_calls" if operation == "search" else "details_calls"
        if self.counts[counter] >= 1:
            raise VideoError("YOUTUBE_REQUEST_BUDGET")
        self.counts[counter] += 1
        owned = self.client is None
        client = self.client or httpx.Client(transport=httpx.HTTPTransport(retries=0))
        try:
            response = client.get("https://www.googleapis.com/youtube/v3/" + operation,
                                  params=params, headers={"X-Goog-Api-Key": self.api_key},
                                  timeout=self.timeout if timeout is None else timeout)
            if response.status_code >= 400:
                try:
                    reason = response.json().get("error", {}).get("errors", [{}])[0].get("reason", "")
                except (ValueError, TypeError, AttributeError, IndexError):
                    reason = ""
                code = {"quotaExceeded": "YOUTUBE_QUOTA_EXHAUSTED", "dailyLimitExceeded": "YOUTUBE_QUOTA_EXHAUSTED",
                        "accessNotConfigured": "YOUTUBE_API_DISABLED", "keyInvalid": "YOUTUBE_KEY_INVALID",
                        "ipRefererBlocked": "YOUTUBE_KEY_RESTRICTION", "forbidden": "YOUTUBE_FORBIDDEN"}.get(reason)
                raise VideoError(code or f"YOUTUBE_HTTP_{response.status_code}")
            value = response.json()
            if not isinstance(value, dict) or not isinstance(value.get("items"), list):
                raise VideoError("YOUTUBE_RESPONSE_INVALID")
            return value["items"]
        except (httpx.HTTPError, ValueError):
            raise VideoError("YOUTUBE_NETWORK_OR_RESPONSE") from None
        finally:
            if owned:
                client.close()

    def details(self, ids, region="KR"):
        return self.get("videos", {"part": "snippet,contentDetails,statistics,status", "id": ",".join(ids), "regionCode": region})


class SearchService:
    """Cache is supplied by caller; one miss performs <=1 search and <=1 batch details."""
    def __init__(self, client, *, cache=None, clock=time):
        self.client, self.cache, self.clock = client, cache if cache is not None else {}, clock

    def search(self, menu, *, synonyms=(), config=None, refresh=False):
        config = config or SearchConfig()
        if not menu.strip() or len(menu) > 200:
            raise VideoError("MENU_INVALID")
        key = hashlib.sha256(json.dumps([normalized(menu), sorted(synonyms), config.model_dump()], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        cached = self.cache.get(key)
        if not refresh and cached and self.clock() - cached[0] < config.ttl_seconds:
            return {**cached[1], "cache_hit": True, "api_counts": {"search_calls": 0, "details_calls": 0}}
        started = monotonic()
        items = self.client.get("search", {"part": "snippet", "q": menu.strip() + " 만드는 법", "type": "video",
                    "order": "relevance", "maxResults": config.max_results, "videoEmbeddable": "true",
                    "relevanceLanguage": config.language, "regionCode": config.region})
        ids = list(dict.fromkeys(item.get("id", {}).get("videoId") for item in items
                    if re.fullmatch(r"[A-Za-z0-9_-]{11}", item.get("id", {}).get("videoId", ""))))
        details = self.client.details(ids, config.region) if ids else []
        candidates, rejected = [], []
        for item in details:
            candidate, reason = filter_candidate(item, menu, synonyms, config)
            if candidate:
                candidates.append(candidate)
            else:
                rejected.append({"video_id": item.get("id"), "reason": reason})
        candidates.sort(key=lambda c: (-c.view_count, -c.like_count, c.video_id))
        for rank, candidate in enumerate(candidates, 1):
            candidate.rank = rank
        result = {"menu": menu, "candidates": [c.model_dump() for c in candidates], "rejected": rejected,
                  "cache_hit": False, "api_counts": dict(self.client.counts), "elapsed_sec": round(monotonic() - started, 3)}
        self.cache[key] = (self.clock(), result)
        return result


def filter_candidate(item, menu, synonyms, config):
    snippet, status, content = (item.get(x, {}) for x in ("snippet", "status", "contentDetails"))
    title, description = snippet.get("title", ""), snippet.get("description", "")
    text = (title + " " + description).casefold()
    seconds = duration_seconds(content.get("duration"))
    restrictions = content.get("regionRestriction", {})
    if status.get("privacyStatus") != "public" or not status.get("embeddable") or status.get("uploadStatus") != "processed":
        return None, "NOT_PUBLIC_EMBEDDABLE"
    if config.region in restrictions.get("blocked", []) or ("allowed" in restrictions and config.region not in restrictions["allowed"]):
        return None, "REGION_RESTRICTED"
    if content.get("contentRating", {}).get("ytRating") == "ytAgeRestricted" or snippet.get("liveBroadcastContent", "none") != "none":
        return None, "AGE_OR_LIVE_RESTRICTED"
    if not config.min_seconds <= seconds <= config.max_seconds:
        return None, "DURATION"
    if any(word.casefold() in text for word in config.excluded_terms):
        return None, "EXCLUDED_TOPIC"
    # Title must name the dish; description-only matches are too broad.
    if not any(normalized(alias) in normalized(title) for alias in (menu, *synonyms) if normalized(alias)):
        return None, "MENU_MISMATCH"
    if not any(word.casefold() in text for word in config.cooking_terms):
        return None, "COOKING_UNCONFIRMED"
    statistics = item.get("statistics", {})
    try:
        candidate = VideoCandidate(video_id=item["id"], url="https://www.youtube.com/watch?v=" + item["id"],
                    title=title, channel=snippet.get("channelTitle", ""), description=description,
                    view_count=max(0, int(statistics.get("viewCount") or 0)),
                    like_count=max(0, int(statistics.get("likeCount") or 0)), duration_sec=seconds,
                    embeddable=True, menu_match=True, selection_reason="메뉴·조리·공개 재생 조건 통과 후 조회수·좋아요순. 안전성 보증 아님.",
                    fetched_at=datetime.now(timezone.utc).isoformat(), rank=1)
    except (ValueError, KeyError, TypeError):
        return None, "INVALID_METADATA"
    return candidate, None
