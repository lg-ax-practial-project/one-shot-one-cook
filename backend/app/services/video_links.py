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
DEADLINE_SEC = 240  # One video, at most two Gemini calls (analysis cap 180 s) plus YouTube metadata.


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


def analyze(owner, data, *, client=None, provider=None):
    """Reuse shared-video scenes, analyze a picked video, or select one for the recipe."""
    from agent.planning.video_link import analysis_from_video_recipe
    from agent.recognition.video_link import VideoLinkError, youtube_video
    from agent.reference_video.analysis import GeminiVideoProvider, analyze_candidates, reference_from_recipe
    from agent.reference_video.search import VideoError, YouTubeClient, video_id_from_url
    from agent.reference_video.selection import select_reference_video

    from app.repositories.db import transaction

    with transaction(owner=owner) as db:
        session = read(db, "session", owner, data["session_id"])
    recipe = next((r for r in originals(_plan(session)) if r.get("recipe_id") == data["recipe_id"]), None)
    if recipe is None:
        raise Failure(409, "STALE_PLAN", "조리 계획이 바뀌었어요. 영상은 처음부터 볼 수 있어요.")
    try:
        url = data.get("url")
        if url is None:
            selection = select_reference_video(
                recipe, provider or GeminiVideoProvider(), plan=_plan(session),
                client_factory=lambda: client or YouTubeClient(timeout=8),
            )
            return selection["analysis"]
        shared_analysis = analysis_from_video_recipe(recipe)
        if shared_analysis and video_id_from_url(url) == shared_analysis["video"]["video_id"]:
            return shared_analysis
        video = youtube_video(client or YouTubeClient(timeout=8), url)
        return analyze_candidates([video.model_dump()], reference_from_recipe(recipe), provider or GeminiVideoProvider())
    except (VideoLinkError, VideoError) as exc:
        log.warning("Reference video segments unavailable code=%s", getattr(exc, "code", type(exc).__name__))
        raise Failure(422, getattr(exc, "code", "VIDEO_UNAVAILABLE"),
                      "영상에서 단계별 장면을 찾지 못했어요. 영상은 처음부터 볼 수 있어요.") from None


def store(db, owner, job, analysis):
    """Attach only the latest request for this recipe, and only to the same plan."""
    from agent.planning.video_link import link_result

    data = job["input"]
    recipe_id = data["recipe_id"]
    session = read(db, "session", owner, data["session_id"])
    latest = (session.get("latest_video_jobs") or {}).get(recipe_id)
    if session["state"] not in {"ready", "cooking"} or (latest and latest != job["job_id"]):
        return {"status": "STALE_PLAN", "linked_tasks": 0}

    current = current_state(session)
    saved_snapshot = data["snapshot"]
    if data.get("url") is None:
        # Starting or advancing cooking can bump the version without changing
        # the recipe or steps. The fingerprint checks still reject a replan.
        saved_snapshot = {**saved_snapshot, "plan_version": current["plan_version"]}
    if analysis is None:
        status = "NO_MATCH" if saved_snapshot["plan_fingerprint"] == current["plan_fingerprint"] else "STALE_PLAN"
        return {"status": status, "linked_tasks": 0}

    outcome = link_result(saved_snapshot, analysis, current)
    if outcome["status"] not in {"LINKED", "NO_MATCH"}:
        return {"status": outcome["status"], "linked_tasks": 0}

    recipe_task_ids = {task_id for task_id, task in saved_snapshot["tasks"].items()
                       if task["recipe_id"] == recipe_id}
    session["video_links"] = [link for link in session.get("video_links", [])
                              if link["task_id"] not in recipe_task_ids] + outcome["links"]
    by_task = {link["task_id"]: link for link in outcome["links"] if link.get("start_sec") is not None}
    for task in session["tasks"]:
        if task["task_id"] not in recipe_task_ids:
            continue
        link = by_task.get(task["task_id"])
        task.update(video_url=link["url"] if link else None,
                    video_start_sec=int(link["start_sec"]) if link else None,
                    video_end_sec=int(link["end_sec"]) if link else None)
    write_session(db, owner, session, bump=False)
    video = analysis["video"]
    return {"status": outcome["status"], "linked_tasks": len(by_task),
            "video_url": video["url"], "video_title": video.get("title")}
