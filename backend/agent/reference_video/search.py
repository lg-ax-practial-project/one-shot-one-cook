"""Bounded YouTube Data API search; all network calls are explicit and counted."""
import hashlib
import json
import os
import re
import unicodedata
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
    # Many real recipe videos are 1-2 minute edits; under 60 s is usually a Short
    # that is too fast to follow as a step reference (PR-5 diagnosis).
    min_seconds: int = Field(default=60, ge=1)
    max_seconds: int = Field(default=1200, ge=1)
    ttl_seconds: int = Field(default=86400, ge=1)
    excluded_terms: tuple[str, ...] = ("먹방", "mukbang", "asmr", "리뷰", "review", "모음", "compilation")
    cooking_terms: tuple[str, ...] = ("만드는", "만들기", "레시피", "요리", "recipe", "cook", "끓이", "끓여", "볶는", "볶아",
                                      "굽는", "구워", "튀기", "튀겨", "무치", "조리법", "how to")


# v3 TASK 4.2: one place for both duration policies. A video the user shares (link, Shorts) is accepted from
# 1 s up to 40 min; the Agent's own reference-video search keeps 60-1,200 s (SearchConfig defaults above).
SHARED_VIDEO_MIN_SECONDS = 1
SHARED_VIDEO_MAX_SECONDS = 2400


def shared_video_config():
    """Filter for a link the user shared: no topic/cooking-word filter, the shared duration policy."""
    return SearchConfig(cooking_terms=("",), excluded_terms=(), min_seconds=SHARED_VIDEO_MIN_SECONDS,
                        max_seconds=SHARED_VIDEO_MAX_SECONDS)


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


YOUTUBE_LINK = re.compile(r"(?<![A-Za-z0-9.@/:=?&%+-])(?:https?://)?(?:[A-Za-z0-9-]+\.)*(?:youtube\.com|youtu\.be)(?::[0-9]*)?(?:[/?#][^\s<>\"'()]*)?",
                          re.IGNORECASE)


def shared_link_text(value):
    """R02: the first YouTube link in pasted share text ("제목 … https://youtu.be/…"), or the text itself.
    A missing scheme or http becomes https; the host is checked by video_id_from_url, not here."""
    text = (value or "").strip()
    match = YOUTUBE_LINK.search(text)
    link = match.group(0) if match else text
    if match and not re.match(r"https?://", link, re.IGNORECASE):
        link = "https://" + link
    return re.sub(r"^http://", "https://", link, flags=re.IGNORECASE)


def video_id_from_url(value):
    """Video id of a YouTube video link: watch?v=, m., youtu.be/, /shorts/, /live/, /embed/, with extra share
    parameters (si, t, list, feature). Pasted share text, no scheme and http are accepted (R02). YouTube Music,
    playlist-only and channel links are refused with their own code so the user is told what to paste instead."""
    from urllib.parse import urlparse, parse_qs
    parsed = urlparse(shared_link_text(value))
    try:
        port = parsed.port
    except ValueError:
        raise VideoError("INVALID_VIDEO_URL") from None
    if parsed.scheme != "https" or parsed.username or parsed.password or port:
        raise VideoError("INVALID_VIDEO_URL")
    host = (parsed.hostname or "").lower()
    if host == "music.youtube.com":
        raise VideoError("VIDEO_MUSIC_LINK")
    youtube = host in {"youtube.com", "www.youtube.com", "m.youtube.com"}
    query = parse_qs(parsed.query)
    if youtube and parsed.path.rstrip("/") == "/playlist" or youtube and parsed.path == "/watch" and not query.get("v") and query.get("list"):
        raise VideoError("VIDEO_PLAYLIST_LINK")
    if youtube and re.match(r"/(@[^/]+|channel/|c/|user/)", parsed.path):
        raise VideoError("VIDEO_CHANNEL_LINK")
    # STEP 5-C TASK 6: app share sheets also give /shorts/<id>, /live/<id> and /embed/<id> links. They name the
    # same video id; the duration and topic filters still decide whether the video is usable.
    path = re.fullmatch(r"/(shorts|live|embed)/([^/]+)/?", parsed.path) if youtube else None
    candidate = (parsed.path.strip("/") if host == "youtu.be" else
                 query.get("v", [""])[0] if youtube and parsed.path == "/watch" else
                 path.group(2) if path else "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", candidate):
        raise VideoError("INVALID_VIDEO_URL")
    return candidate


def canonical_video_url(value):
    return "https://www.youtube.com/watch?v=" + video_id_from_url(value)


def normalized(value):
    return re.sub(r"[\W_]+", "", value).casefold()


SPELLING_VARIANTS = (("뭇국", "무국"),)
# v2 (TASK 1-2): titles naming a related word of the recipe are kept as weaker candidates; v1 cached lists lack them.
FILTER_VERSION = "reference-video-filter/v2"


def video_terms(value):
    """Spacing/punctuation-free text with general spelling and ingredient aliases folded the same way on
    both sides (뭇국/무국, 소고기/쇠고기, 계란/달걀). Not a per-menu rule."""
    from agent.recognition.quality import POLICY
    text = normalized(unicodedata.normalize("NFKC", value or ""))
    for variant, standard in SPELLING_VARIANTS:
        text = text.replace(variant, standard)
    for source, target in POLICY.get("ingredient_aliases", {}).items():
        source, target = normalized(source), normalized(target)
        if source and source != target:
            text = text.replace(source, target)
    return text


def menu_title_match(menu, title, description="", synonyms=()):
    """Title must name the dish: the whole menu or a listed alias, or the head noun with every modifier
    (e.g. protein) shown in the title or description. Same generic rule as external recipe matching."""
    from agent.recognition.quality import POLICY, compact
    key = compact(menu)
    aliases = [menu, *synonyms, *POLICY.get("menu_aliases", {}).get(key, []),
               *POLICY.get("reference_video", {}).get("title_aliases", {}).get(key, [])]
    text = video_terms(title)
    if any(video_terms(alias) and video_terms(alias) in text for alias in aliases):
        return "TITLE_CONTAINS_MENU"
    tokens = unicodedata.normalize("NFKC", menu).split()
    if len(tokens) < 2 or not video_terms(tokens[-1]) or video_terms(tokens[-1]) not in text:
        return None
    pool = text + "|" + video_terms(description)
    modifiers = POLICY.get("external_recipe", {}).get("modifier_aliases", {})
    if all(any(video_terms(x) and video_terms(x) in pool for x in [m, *modifiers.get(compact(m), [])]) for m in tokens[:-1]):
        return "HEAD_IN_TITLE_MODIFIER_SUPPORTED"
    return None


RATE_LIMIT_RETRIES = 1
RATE_LIMIT_PAUSE_SEC = 2.0


class YouTubeClient:
    def __init__(self, *, client=None, api_key=None, timeout=20, sleep=None):
        import time as _time
        self.sleep = sleep or _time.sleep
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
            for attempt in range(RATE_LIMIT_RETRIES + 1):
                response = client.get("https://www.googleapis.com/youtube/v3/" + operation,
                                      params=params, headers={"X-Goog-Api-Key": self.api_key},
                                      timeout=self.timeout if timeout is None else timeout)
                if response.status_code != 429 or attempt == RATE_LIMIT_RETRIES:
                    break
                # 12/19 prod: 21 of 41 searches answered 429 (short-term rate limit, not the daily quota). One
                # retry after a pause; the request is still counted once.
                self.counts["rate_limit_retries"] = self.counts.get("rate_limit_retries", 0) + 1
                self.sleep(RATE_LIMIT_PAUSE_SEC * (attempt + 1))
            if response.status_code >= 400:
                try:
                    reason = response.json().get("error", {}).get("errors", [{}])[0].get("reason", "")
                except (ValueError, TypeError, AttributeError, IndexError):
                    reason = ""
                code = {"quotaExceeded": "YOUTUBE_QUOTA_EXHAUSTED", "dailyLimitExceeded": "YOUTUBE_QUOTA_EXHAUSTED",
                        "accessNotConfigured": "YOUTUBE_API_DISABLED", "keyInvalid": "YOUTUBE_KEY_INVALID",
                        "ipRefererBlocked": "YOUTUBE_KEY_RESTRICTION", "forbidden": "YOUTUBE_FORBIDDEN",
                        "rateLimitExceeded": "YOUTUBE_RATE_LIMITED", "userRateLimitExceeded": "YOUTUBE_RATE_LIMITED"}.get(reason)
                if code is None and response.status_code == 429:
                    code = "YOUTUBE_RATE_LIMITED"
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

    def search(self, menu, *, synonyms=(), config=None, refresh=False, query=None, related=(), empty_ttl=None):
        """query: optional search text built by code from the recipe (selection.build_query); the default stays
        "<menu> 만드는 법". Candidates are always filtered against the menu itself.

        related: words of the same recipe (its main ingredient, translated names). A video whose title does not
        name the menu but names one of them is kept as a weaker candidate (menu_match=False): whether it is the same
        dish is decided by watching it, not by its title. empty_ttl: shorter life for a search that kept nothing, so
        a failed search is not reused for a whole day."""
        config = config or SearchConfig()
        if not menu.strip() or len(menu) > 200 or (query is not None and not 0 < len(query.strip()) <= 200):
            raise VideoError("MENU_INVALID")
        related = tuple(dict.fromkeys(w for w in related if isinstance(w, str) and len(video_terms(w)) >= 2))
        parts = [FILTER_VERSION, normalized(menu), sorted(synonyms), config.model_dump(), sorted(related)] + \
            ([normalized(query)] if query else [])
        key = hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        cached = self.cache.get(key)
        if not refresh and cached and self.clock() - cached[0] < (
                config.ttl_seconds if cached[1].get("candidates") or empty_ttl is None else empty_ttl):
            return {**cached[1], "cache_hit": True, "api_counts": {"search_calls": 0, "details_calls": 0}}
        started = monotonic()
        query = query.strip() if query else menu.strip() + " 만드는 법"
        items = self.client.get("search", {"part": "snippet", "q": query, "type": "video",
                    "order": "relevance", "maxResults": config.max_results, "videoEmbeddable": "true",
                    "relevanceLanguage": config.language, "regionCode": config.region})
        ids = list(dict.fromkeys(item.get("id", {}).get("videoId") for item in items
                    if re.fullmatch(r"[A-Za-z0-9_-]{11}", item.get("id", {}).get("videoId", ""))))
        details = self.client.details(ids, config.region) if ids else []
        candidates, rejected = [], []
        for item in details:
            candidate, reason = filter_candidate(item, menu, synonyms, config, related)
            if candidate:
                candidates.append(candidate)
            else:
                rejected.append({"video_id": item.get("id"), "reason": reason})
        candidates.sort(key=lambda c: (not c.menu_match, -c.view_count, -c.like_count, c.video_id))
        for rank, candidate in enumerate(candidates, 1):
            candidate.rank = rank
        reasons = {}
        for item in rejected:
            reasons[item["reason"]] = reasons.get(item["reason"], 0) + 1
        diagnostics = {"query": query, "search_results": len(items), "unique_video_ids": len(ids),
                       "details_returned": len(details), "rejected_by_reason": reasons, "final_candidates": len(candidates),
                       "basis": "YOUTUBE_METADATA_ONLY"}
        result = {"menu": menu, "candidates": [c.model_dump() for c in candidates], "rejected": rejected, "diagnostics": diagnostics,
                  "cache_hit": False, "api_counts": dict(self.client.counts), "elapsed_sec": round(monotonic() - started, 3)}
        if hasattr(self.cache, "put"):
            self.cache.put(key, (self.clock(), result))
        else:
            self.cache[key] = (self.clock(), result)
        return result


def filter_candidate(item, menu, synonyms, config, related=()):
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
    match = menu_title_match(menu, title, description, synonyms)
    if not match and related:
        # TASK 1-2: a title may call the same dish by another name (제육볶음 for 제육불고기) or name only its main
        # ingredient; kept as a weaker candidate, the analysis decides whether it is the same dish.
        title_terms = video_terms(title)
        word = next((w for w in related if video_terms(w) in title_terms), None)
        match = f"RELATED_WORD_IN_TITLE({word})" if word else None
    if not match:
        return None, "MENU_MISMATCH"
    if not any(word.casefold() in text for word in config.cooking_terms):
        return None, "COOKING_UNCONFIRMED"
    statistics = item.get("statistics", {})
    try:
        candidate = VideoCandidate(video_id=item["id"], url="https://www.youtube.com/watch?v=" + item["id"],
                    title=title, channel=snippet.get("channelTitle", ""), description=description,
                    view_count=max(0, int(statistics.get("viewCount") or 0)),
                    like_count=max(0, int(statistics.get("likeCount") or 0)), duration_sec=seconds,
                    embeddable=True, menu_match=not match.startswith("RELATED_WORD"), selection_reason=f"메뉴({match})·조리·공개 재생 조건 통과 후 조회수·좋아요순. 메타데이터 기준이며 영상 내용 분석·안전성 보증 아님.",
                    fetched_at=datetime.now(timezone.utc).isoformat(), rank=1)
    except (ValueError, KeyError, TypeError):
        return None, "INVALID_METADATA"
    return candidate, None
