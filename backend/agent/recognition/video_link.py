"""Shared cooking-video link → menu identity → DB menus of the same identity (service path).

Same policy as the development Streamlit video adapter (playground/video_adapter.py, owned by the Streamlit
work and left unchanged): Gemini identifies the dish from the video media, the exact composite menu is looked
up first, and only when it is missing and the identification is certain are the component dishes looked up
(at most one same-identity DB menu per component, so at most two menus for Planning). Nothing is confirmed
without the user's choice, and the DB recipe may differ from the video.
"""
from agent.recognition.errors import RecognitionPermanentError

NOTICE = "영상의 조리법과 DB 레시피는 재료·분량·순서가 다를 수 있어요. 직접 확인하고 메뉴를 골라 주세요."


class VideoLinkError(RuntimeError):
    def __init__(self, code, *, api_counts=None):
        self.code = code
        self.api_counts = api_counts or {}
        super().__init__(code)


def same_menu(menu_name, text):
    """Identity, not similarity: the same title or a listed alias of it (e.g. 카레라이스 for 카레)."""
    from agent.recognition.quality import POLICY, compact

    key = compact(menu_name)
    aliases = [menu_name, *POLICY.get("menu_aliases", {}).get(key, []),
               *POLICY.get("reference_video", {}).get("title_aliases", {}).get(key, [])]
    return compact(text) in {compact(alias) for alias in aliases}


def db_lookup(identity, recognize):
    from agent.recognition.nodes import identified_menus

    name = identity["menu_name"]
    tokens = name.split()
    with identified_menus(name, " ".join(tokens[:-1]), tokens[-1] if tokens else ""):
        # G01: the name comes from the video media itself, so its title lookup needs no second intent call.
        return _db_lookup(identity, recognize, name, tokens)


def _db_lookup(identity, recognize, name, tokens):
    lookup = recognize({"kind": "TEXT", "text": name})
    if lookup.get("status") != "NO_MATCH" or len(tokens) < 2 or identity.get("uncertain") is not False:
        return {**lookup, "lookup_basis": "EXACT_MENU"}
    components = []
    for text in (" ".join(tokens[:-1]), tokens[-1]):
        found = recognize({"kind": "TEXT", "text": text})
        same = [c for c in found.get("candidates", []) if same_menu(c.get("menu_name", ""), text)][:1]
        components.append({"text": text, "status": found.get("status"), "candidates": same})
    candidates = [c for part in components for c in part["candidates"]]
    return {**lookup, "status": "CANDIDATES" if candidates else "NO_MATCH", "candidates": candidates,
            "lookup_basis": "COMPONENT_DISHES", "identified_menu": name, "components": components,
            "requires_user_confirmation": True}


def youtube_video(client, url):
    from agent.reference_video.search import VideoCandidate, VideoError, filter_candidate, shared_video_config, video_id_from_url

    try:
        video_id = video_id_from_url(url)
    except (VideoError, ValueError):
        raise VideoLinkError("VIDEO_UNSUPPORTED") from None
    details = client.details([video_id])
    if not details:
        raise VideoLinkError("VIDEO_UNAVAILABLE")
    item = details[0]
    candidate, reason = filter_candidate(item, item.get("snippet", {}).get("title", ""), (),
                                         shared_video_config())
    if candidate is None:
        raise VideoLinkError(reason or "VIDEO_UNAVAILABLE")
    return VideoCandidate.model_validate(candidate.model_dump())


def shared_video_recipe(video, result, in_description, runtime=None):
    """R04 (same order as playground/video_adapter.video_recipe): {origin, planning_source, report}.
    The description recipe first, else the recipe Gemini extracted in the same identity call, else none.
    origin is 'video_description', 'shared_video' or None; a failure never hides the identity result."""
    from agent.reference_video.video_recipe import description_recipe_source, video_recipe_source

    name = result["identity"]["menu_name"]
    source, report, described = None, {}, None
    try:
        if in_description:
            source, described = description_recipe_source(video, name, runtime=runtime)
        if source is None:
            source, report = video_recipe_source(result.get("video_recipe_raw"), video, name)
        else:
            report = described
    except Exception as exc:  # noqa: BLE001
        source, report = None, {"issues": ["VIDEO_RECIPE_FAILED · " + type(exc).__name__]}
    if described is not None and source is not None and source["source"]["kind"] == "shared_video":
        report = {**report, "description_issues": described.get("issues")}
    return {"origin": source["source"]["kind"] if source else None, "planning_source": source, "report": report}


def recognize_video_link(url, *, client=None, provider=None, recognize=None, model=None, extract_recipe=False,
                         description_runtime=None):
    """Return {identity, video, db_lookup, notice, api_counts}. Raises VideoLinkError without retrying.

    extract_recipe=True (R04) asks the same single Gemini call for the video's own recipe and adds
    ``video_recipe`` = shared_video_recipe(...). Off by default, so the existing result is unchanged."""
    from agent.reference_video.analysis import GeminiVideoProvider, identify_shared_video
    from agent.reference_video.search import VideoError, YouTubeClient

    client = client or YouTubeClient()
    counts = {}
    try:
        video = youtube_video(client, url)
        counts.update(getattr(client, "counts", {}))
        in_description = False
        if extract_recipe:
            from agent.reference_video.video_recipe import description_has_recipe
            in_description = description_has_recipe(video.description)
        result = identify_shared_video(video, provider or GeminiVideoProvider(model=model),
                                       extract_recipe=extract_recipe)
    except VideoLinkError as exc:
        exc.api_counts = {**counts, **dict(getattr(client, "counts", {}))}
        raise
    except VideoError as exc:
        # Video calls are costly: never retried automatically; the user can submit the link again.
        raise VideoLinkError(exc.code, api_counts={**counts, **getattr(exc, "api_counts", {})}) from None
    except RecognitionPermanentError as exc:
        raise VideoLinkError(exc.code, api_counts=counts) from None
    if recognize is None:
        from agent.entrypoints import run_menu_recognition_detailed as recognize
    try:
        lookup = db_lookup(result["identity"], recognize)
    except RecognitionPermanentError:
        lookup = {"status": "UNAVAILABLE", "candidates": [], "issues": ["DB_LOOKUP_UNAVAILABLE"]}
    recipe = shared_video_recipe(video, result, in_description, description_runtime) if extract_recipe else None
    return {"schema_version": "video-link-recognition/v1", "identity": result["identity"],
            **({"video_recipe": recipe} if recipe is not None else {}),
            "video": {k: result["video"].get(k) for k in ("video_id", "url", "title", "channel", "duration_sec") if k in result["video"]},
            "model": result.get("model"), "db_lookup": lookup, "notice": NOTICE,
            "api_counts": {**dict(getattr(client, "counts", {})), **result.get("api_counts", {})},
            "usage": result.get("usage"), "elapsed_sec": result.get("elapsed_sec")}
