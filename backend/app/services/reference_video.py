from hashlib import sha256

from agent.reference_video.search import SearchConfig, SearchService, VideoError, YouTubeClient
from agent.reference_video.verified import for_menu
from pydantic import ValidationError
from redis import Redis
from redis.exceptions import RedisError

from app.repositories.db import Failure, demand
from app.schemas.contracts import ReferenceVideo, ReferenceVideos


SEARCH_CONFIG = SearchConfig()
SERVICE_ERRORS = {
    "YOUTUBE_NOT_CONFIGURED", "YOUTUBE_QUOTA_EXHAUSTED", "YOUTUBE_KEY_INVALID",
    "YOUTUBE_API_DISABLED", "YOUTUBE_KEY_RESTRICTION", "YOUTUBE_FORBIDDEN", "YOUTUBE_QUOTA_RESERVED",
}


def find(query: str, *, cache: Redis) -> ReferenceVideos:
    menu = " ".join(query.split())
    demand(menu, "INVALID_INPUT", "메뉴 이름을 입력해 주세요.", 422)
    digest = sha256(menu.casefold().encode("utf-8")).hexdigest()
    # v3: a verified video for the menu is listed first (P0 TASK 1).
    key = f"reference-video:v3:{digest}"
    try:
        cached = cache.get(key)
        if cached is not None:
            try:
                return ReferenceVideos.model_validate_json(cached)
            except ValidationError:
                pass

        verified, failed = for_menu(menu), False
        client = YouTubeClient(timeout=8)
        try:
            if not _quota_allows():
                # v8 (12/19 prod): this title list searched past the daily reserve kept for recipe-based selection.
                raise VideoError("YOUTUBE_QUOTA_RESERVED")
            result = SearchService(client).search(menu, config=SEARCH_CONFIG)
        except VideoError as exc:
            if verified is None:
                status = 503 if exc.code in SERVICE_ERRORS else 502
                raise Failure(status, exc.code, "참고 영상을 찾지 못했어요.") from None
            result, failed = {"candidates": []}, True  # verified video still offered; not cached so search is retried
        finally:
            _record_quota(client)

        listed = ([{"title": verified["title"], "url": verified["url"]}] if verified else []) + [
            video for video in result["candidates"] if not verified or video["url"] != verified["url"]]
        videos = ReferenceVideos(videos=[
            ReferenceVideo(title=video["title"], url=video["url"])
            for video in listed[:3]
        ])
        if failed:
            return videos
        cache.setex(key, SEARCH_CONFIG.ttl_seconds, videos.model_dump_json())
        return videos
    except RedisError:
        raise Failure(503, "QUEUE_UNAVAILABLE", "Redis에 연결할 수 없어요.") from None


def _quota_allows():
    """One search and its details call must leave the server-wide daily reserve (same counter as the selection)."""
    try:
        from agent.reference_video.quota import YOUTUBE_DETAILS_UNITS, YOUTUBE_SEARCH_UNITS
        from app.services.video_links import daily_quota

        return daily_quota().allows("youtube_units", YOUTUBE_SEARCH_UNITS + YOUTUBE_DETAILS_UNITS)
    except Exception:  # noqa: BLE001 - bookkeeping never blocks the list
        return True


def _record_quota(client):
    """The menu-title list spends the same daily YouTube quota as the recipe-based selection (TASK 1-3)."""
    try:
        from agent.reference_video.quota import YOUTUBE_DETAILS_UNITS, YOUTUBE_SEARCH_UNITS
        from app.services.video_links import daily_quota

        daily_quota().record("youtube_units", client.counts.get("search_calls", 0) * YOUTUBE_SEARCH_UNITS
                             + client.counts.get("details_calls", 0) * YOUTUBE_DETAILS_UNITS)
    except Exception:  # noqa: BLE001 - bookkeeping only
        pass
