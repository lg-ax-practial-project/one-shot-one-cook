"""Select reference videos and store per-step segments for Agent cooking sessions.

The Agent already has every piece: `agent.reference_video.analysis` watches the video once with Gemini and
maps recipe steps to scenes, and `agent.planning.video_link` turns that map into task links and refuses a
result for an older plan. This module is only the middle layer: it queues the work, runs it in the worker
and stores the links on the session tasks (video_start_sec / video_end_sec / video_url).

A video is never on the cooking path: any failure leaves the steps without segments and the video still
plays from the start, as before.
"""
import copy
import logging

from app.core import config
from app.repositories.db import Failure, demand, put, read, write_session
from app.services.jobs import enqueue

log = logging.getLogger(__name__)
KIND = "video_link"
DEADLINE_SEC = 280  # Worker hard limit is 300 s: Korean search (<=2 analyses), then English/native (1 each), 240 s cap.
SELECTION_SECONDS = 240


def _plan(session):
    return ((session.get("planning_result") or {}).get("plan")) or {}


def originals(plan):
    """Original recipes with a step_key on every step (DB rows have one; fixtures may not)."""
    recipes = copy.deepcopy(plan.get("recipes") or [])
    for recipe in recipes:
        for index, step in enumerate(recipe.get("steps") or [], start=1):
            if isinstance(step, dict) and not step.get("step_key"):
                step["step_key"] = f"step-{step.get('seq') or index}"
    return recipes


def snapshot(session):
    """What the link must still match when the analysis comes back (Agent link_request + start_job)."""
    from agent.planning.video_link import link_request, start_job

    plan = _plan(session)
    request = link_request(plan, originals(plan))
    return start_job(request, session["session_id"], session["plan_version"])


def current_state(session):
    from agent.planning.video_link import link_request

    fresh = link_request(_plan(session), originals(_plan(session)))
    return {"plan_version": session["plan_version"], "plan_fingerprint": fresh["plan_fingerprint"],
            "tasks": {key: entry["task_version"] for key, entry in fresh["tasks"].items()},
            "recipes": {key: value["recipe_fingerprint"] for key, value in fresh["recipes"].items()}}


def submit(db, owner, session, body):
    demand(config.VIDEO_LINK_RECOGNITION_ENABLED or config.ENV in {"local", "test"},
           "FEATURE_DISABLED", "영상 구간 연결이 아직 열리지 않았어요. 영상은 처음부터 볼 수 있어요.", 503)
    demand(session.get("cooking_engine") == "agent" and session["state"] in {"ready", "cooking"},
           "INVALID_STATE", "맞춤 조리 계획에서만 영상 구간을 연결할 수 있어요.", 409)
    recipe = next((r for r in originals(_plan(session)) if r.get("recipe_id") == body.recipe_id), None)
    demand(recipe is not None, "NOT_FOUND", "이 조리 계획에 없는 레시피예요.", 404)
    job = enqueue(db, owner, None, KIND, {"session_id": session["session_id"], "recipe_id": body.recipe_id,
                                          "url": body.url, "snapshot": snapshot(session)})
    job["deadline"] = job["deadline"] - 90 + DEADLINE_SEC
    put(db, "job", owner, job["job_id"], job)
    session.setdefault("latest_video_jobs", {})[body.recipe_id] = job["job_id"]
    write_session(db, owner, session, bump=False)
    return {"job_id": job["job_id"], "session_id": session["session_id"], "plan_version": session["plan_version"]}


ANALYSIS_CACHE = "video_analysis"    # Gemini scene analysis per (video, recipe content, model, prompt version)
SELECTION_CACHE = "video_selection"  # settled selection per (recipe, plan tasks, query)
CHOSEN_VIDEO = "recipe_video"        # video a selection settled on per recipe fingerprint, reused next time


def _caches():
    from app.repositories.shared_cache import RecordCache

    return RecordCache(ANALYSIS_CACHE), RecordCache(SELECTION_CACHE), RecordCache(CHOSEN_VIDEO)


def preferred_video(recipe, chosen=None):
    """(url, info) for the recipe's verified video, else the video an earlier selection settled on."""
    from agent.planning.video_link import recipe_fingerprint
    from agent.reference_video.verified import for_recipe

    entry = for_recipe(recipe)
    if entry:
        return entry["url"], entry
    remembered = chosen.get(recipe_fingerprint(recipe)) if chosen is not None else None
    if isinstance(remembered, dict) and remembered.get("url"):
        return remembered["url"], remembered
    return None, None


def analyze(owner, data, *, client=None, provider=None, caches=None):
    """Reuse shared-video scenes, analyze a picked video, or select one for the recipe.

    Scene analyses are kept server-wide (shared records), so the same video for the same recipe is analysed once;
    the per-task timeline is mapped again from the stored scenes for whatever plan is current when it is stored."""
    from agent.planning.video_link import analysis_from_video_recipe, recipe_fingerprint
    from agent.recognition.video_link import VideoLinkError, youtube_video
    from agent.reference_video.analysis import GeminiVideoProvider, analyze_candidates, reference_from_recipe
    from agent.reference_video.languages import search_languages
    from agent.reference_video.search import VideoError, YouTubeClient, video_id_from_url
    from agent.reference_video.selection import select_reference_video

    from app.repositories.db import transaction

    with transaction(owner=owner) as db:
        session = read(db, "session", owner, data["session_id"])
    recipe = next((r for r in originals(_plan(session)) if r.get("recipe_id") == data["recipe_id"]), None)
    if recipe is None:
        raise Failure(409, "STALE_PLAN", "조리 계획이 바뀌었어요. 영상은 처음부터 볼 수 있어요.")
    analysis_cache, selection_cache, chosen = caches or _caches()
    try:
        url = data.get("url")
        if url is None:
            verified_url, info = preferred_video(recipe, chosen)
            video_provider = provider or GeminiVideoProvider()
            selection = select_reference_video(
                recipe, video_provider, plan=_plan(session),
                client_factory=lambda: client or YouTubeClient(timeout=8),
                cache=analysis_cache, selection_cache=selection_cache,
                verified_url=verified_url, verified_info=info, deadline_sec=SELECTION_SECONDS,
                # P0 TASK 3: Korean first, then English and the dish's own language when no Korean video fits.
                languages=lambda menu, core: search_languages(menu, core, model=getattr(video_provider, "model", None),
                                                              cache=analysis_cache),
            )
            picked = selection.get("selected_video") or {}
            if selection.get("status") == "SELECTED" and picked.get("origin") == "SEARCH":
                chosen.put(recipe_fingerprint(recipe), {k: picked.get(k) for k in
                                                        ("video_id", "url", "title", "channel", "duration_sec")})
            counts = selection.get("api_counts") or {}
            log.info("Reference video selection recipe=%s status=%s reason=%s origin=%s video=%s cache_hit=%s "
                     "youtube_search=%s youtube_details=%s gemini=%s translation=%s languages=%s elapsed=%.1fs",
                     recipe.get("recipe_id"), selection.get("status"), selection.get("unselected_reason"),
                     picked.get("origin"), picked.get("video_id"), selection.get("cache_hit"),
                     counts.get("youtube_search_calls"), counts.get("youtube_details_calls"), counts.get("gemini_calls"),
                     counts.get("translation_calls", 0),
                     ",".join(["ko"] + [w.get("language", "?") for w in selection.get("wider_searches") or []]),
                     selection.get("request_elapsed_sec") or 0.0)
            # Kept with the job result so the measured calls and time can be read without server logs.
            metrics = {"api_counts": counts, "elapsed_sec": selection.get("request_elapsed_sec"),
                       "cache_hit": bool(selection.get("cache_hit")), "origin": picked.get("origin"),
                       "video_id": picked.get("video_id"), "reason": selection.get("unselected_reason"),
                       "languages": ["ko"] + [w.get("language") for w in selection.get("wider_searches") or []],
                       "searches": [{"language": "ko", **{k: (selection.get("search") or {}).get(k) for k in
                                                          ("query", "results", "passed_filter", "rejected_by_reason")}}]
                       + [{k: w.get(k) for k in ("language", "query", "results", "passed_filter", "rejected_by_reason",
                                                 "error", "skipped")} for w in selection.get("wider_searches") or []],
                       # Why each watched video was or was not used (match rate against the threshold, or an error).
                       "analyzed": [{k: a.get(k) for k in ("video_id", "origin", "language", "video_tasks", "matched_tasks",
                                                           "match_rate", "threshold", "main_cooking_tasks",
                                                           "main_cooking_matched", "fit", "unfit_reason", "error")}
                                    for a in selection.get("analyzed") or []]}
            if selection.get("analysis") is None:
                return {"no_video": True, "selection_metrics": metrics}
            return {**selection["analysis"], "selection_metrics": metrics}
        shared_analysis = analysis_from_video_recipe(recipe)
        if shared_analysis and video_id_from_url(url) == shared_analysis["video"]["video_id"]:
            return shared_analysis
        video = youtube_video(client or YouTubeClient(timeout=8), url)
        return analyze_candidates([video.model_dump()], reference_from_recipe(recipe), provider or GeminiVideoProvider(),
                                  cache=analysis_cache)
    except (VideoLinkError, VideoError) as exc:
        log.warning("Reference video segments unavailable code=%s", getattr(exc, "code", type(exc).__name__))
        raise Failure(422, getattr(exc, "code", "VIDEO_UNAVAILABLE"),
                      "영상에서 단계별 장면을 찾지 못했어요. 영상은 처음부터 볼 수 있어요.") from None


def _link(session, recipe_id, analysis):
    """Map stored scenes onto the session's current plan. Returns the Agent link outcome and the recipe's task ids.

    The scene analysis belongs to the video and the recipe content; the task mapping belongs to the plan. So the
    snapshot is taken from the session as it is now, not from when the job started: starting cooking or moving
    between steps (which bump plan_version) no longer throws the analysis away, and after a real replan the
    changed steps are matched again against the same scenes. A different recipe content is still refused
    (STALE_RECIPE) because its scenes were never checked against it."""
    from agent.planning.video_link import link_result

    fresh = snapshot(session)
    outcome = link_result(fresh, analysis, current_state(session))
    task_ids = {task_id for task_id, task in fresh["tasks"].items() if task["recipe_id"] == recipe_id}
    return outcome, task_ids


def _apply(session, recipe_id, outcome, task_ids):
    session["video_links"] = [link for link in session.get("video_links", [])
                              if link["task_id"] not in task_ids] + outcome["links"]
    by_task = {link["task_id"]: link for link in outcome["links"] if link.get("start_sec") is not None}
    for task in session["tasks"]:
        if task.get("recipe_id") != recipe_id:
            continue
        link = by_task.get(task["task_id"])
        task.update(video_url=link["url"] if link else None,
                    video_start_sec=int(link["start_sec"]) if link else None,
                    video_end_sec=int(link["end_sec"]) if link else None)
    return len(by_task)


def store(db, owner, job, analysis):
    """Attach only the latest request for this recipe, mapped onto the plan as it is now."""
    data = job["input"]
    recipe_id = data["recipe_id"]
    session = read(db, "session", owner, data["session_id"])
    latest = (session.get("latest_video_jobs") or {}).get(recipe_id)
    if session["state"] not in {"ready", "cooking"} or (latest and latest != job["job_id"]):
        return {"status": "STALE_PLAN", "linked_tasks": 0}
    if recipe_id not in {r.get("recipe_id") for r in originals(_plan(session))}:
        return {"status": "STALE_PLAN", "linked_tasks": 0}
    metrics = (analysis or {}).get("selection_metrics")
    if analysis is None or analysis.get("no_video"):
        return {"status": "NO_MATCH", "linked_tasks": 0, "metrics": metrics}

    outcome, task_ids = _link(session, recipe_id, analysis)
    if outcome["status"] not in {"LINKED", "NO_MATCH"}:
        return {"status": outcome["status"], "linked_tasks": 0}
    linked = _apply(session, recipe_id, outcome, task_ids)
    # Kept with the session so a later replan of the same recipe is mapped again without a new video call.
    session.setdefault("video_analyses", {})[recipe_id] = analysis
    write_session(db, owner, session, bump=False)
    video = analysis["video"]
    return {"status": outcome["status"], "linked_tasks": linked,
            "video_url": video["url"], "video_title": video.get("title"), "metrics": metrics}


def relink(session):
    """After a new plan is stored (replan), map each kept analysis onto the new tasks. Never raises."""
    for recipe_id, analysis in list((session.get("video_analyses") or {}).items()):
        try:
            if recipe_id not in {r.get("recipe_id") for r in originals(_plan(session))}:
                continue
            outcome, task_ids = _link(session, recipe_id, analysis)
            if outcome["status"] in {"LINKED", "NO_MATCH"}:
                _apply(session, recipe_id, outcome, task_ids)
        except Exception as exc:  # noqa: BLE001 - a video problem never blocks the plan
            log.warning("Video relink skipped recipe=%s error=%s", recipe_id, type(exc).__name__)
