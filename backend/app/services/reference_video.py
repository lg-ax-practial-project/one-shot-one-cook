from hashlib import sha256

from agent.reference_video.search import SearchConfig, SearchService, VideoError, YouTubeClient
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
    # Do not serve results cached before the new title aliases and filters.
    key = f"reference-video:v2:{digest}"
    try:
        cached = cache.get(key)
        if cached is not None:
            try:
                return ReferenceVideos.model_validate_json(cached)
            except ValidationError:
                pass

        try:
            result = SearchService(YouTubeClient(timeout=8)).search(menu, config=SEARCH_CONFIG)
        except VideoError as exc:
            status = 503 if exc.code in SERVICE_ERRORS else 502
            raise Failure(status, exc.code, "참고 영상을 찾지 못했어요.") from None

        videos = ReferenceVideos(videos=[
            ReferenceVideo(title=video["title"], url=video["url"])
            for video in result["candidates"][:3]
        ])
        cache.setex(key, SEARCH_CONFIG.ttl_seconds, videos.model_dump_json())
        return videos
    except RedisError:
        raise Failure(503, "QUEUE_UNAVAILABLE", "Redis에 연결할 수 없어요.") from None
