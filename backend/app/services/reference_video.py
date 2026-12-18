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
    "YOUTUBE_API_DISABLED", "YOUTUBE_KEY_RESTRICTION", "YOUTUBE_FORBIDDEN",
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
        try:
            result = SearchService(YouTubeClient(timeout=8)).search(menu, config=SEARCH_CONFIG)
        except VideoError as exc:
            if verified is None:
                status = 503 if exc.code in SERVICE_ERRORS else 502
                raise Failure(status, exc.code, "참고 영상을 찾지 못했어요.") from None
            result, failed = {"candidates": []}, True  # verified video still offered; not cached so search is retried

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
