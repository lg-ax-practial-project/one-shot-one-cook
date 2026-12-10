"""Shared-link menu identification for the service (TASK-3).

The Agent identifies the dish from the video itself (YouTube metadata check, then Gemini
fileData). It returns only a menu name: the app looks that name up in the catalog and the
user picks a recipe. Nothing is confirmed or planned from the video here.
"""
from app.repositories.db import Failure
from app.schemas.contracts import MenuResult

# Media we could not use: the user is asked for the menu name instead of failing the job.
SEARCH_BY_NAME = {
    "INVALID_VIDEO_URL",
    "VIDEO_UNAVAILABLE",
    "VIDEO_IDENTITY_UNCONFIRMED",
    "NOT_PUBLIC_EMBEDDABLE",
    "REGION_RESTRICTED",
    "AGE_OR_LIVE_RESTRICTED",
    "DURATION",
    "EXCLUDED_TOPIC",
    "MENU_MISMATCH",
    "COOKING_UNCONFIRMED",
}


def by_name(source):
    return MenuResult(
        source=source, detected_ingredients=[], recipe_ids=[], next_action="search_by_name"
    )


def shared_video(url, client):
    from agent.reference_video.search import (
        SearchConfig, VideoError, filter_candidate, video_id_from_url,
    )

    details = client.details([video_id_from_url(url)])
    if not details:
        raise VideoError("VIDEO_UNAVAILABLE")
    item = details[0]
    title = item.get("snippet", {}).get("title", "")
    # Playback conditions only: the title is matched against itself, the dish comes from the media.
    candidate, reason = filter_candidate(
        item, title, (), SearchConfig(cooking_terms=("",), excluded_terms=())
    )
    if candidate is None:
        raise VideoError(reason)
    return candidate


def catalog_name(name, search):
    """A combined dish the catalog lacks ("치킨 가라아게 카레") is offered as its parts
    ("치킨 가라아게 / 카레"); the app looks each part up and the user still picks one recipe."""
    tokens = name.split()
    try:
        if len(tokens) < 2 or search(name):
            return name
        parts = [part for part in (" ".join(tokens[:-1]), tokens[-1]) if search(part)]
    except Exception:
        return name
    return " / ".join(parts) if parts else name


def recognize_link(data, *, client=None, provider=None, search=None):
    from agent.reference_video.analysis import GeminiVideoProvider, identify_shared_video
    from agent.reference_video.search import VideoError, YouTubeClient

    if search is None:
        from app.repositories.catalog import recipes as search
    try:
        video = shared_video(data["url"], client or YouTubeClient())
        result = identify_shared_video(video, provider or GeminiVideoProvider())
    except VideoError as exc:
        if exc.code in SEARCH_BY_NAME:
            return by_name("video_link")
        raise Failure(
            503, "ANALYSIS_UNAVAILABLE", "영상 분석을 지금 할 수 없어요. 메뉴 이름으로 찾아 주세요."
        ) from None
    name = (result["identity"].get("menu_name") or "").strip()[:80]
    if not name:
        return by_name("video_link")
    name = catalog_name(name, search)
    return MenuResult(
        source="video_link",
        detected_ingredients=[],
        recipe_ids=[],
        next_action="confirm_menu",
        dish_name=name,
    )
