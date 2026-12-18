import logging
import time
from importlib import import_module

from app.core import config
from app.repositories import external_recipes
from app.repositories.db import Failure, put, read, task_for, transaction, uid, write_session
from app.schemas.contracts import (
    AgentPhotoInput,
    AgentPlanInput,
    IngredientRecognitionOutput,
    MenuPlanPreview,
    MenuResult,
    VideoRecipePreview,
    VideoLinkResult,
    PhotoOutput,
    PlanOutput,
    PlanningPreview,
    ReferencePlanOutput,
    Task,
)
from app.services import detailed_planning, planning_preview
from app.services.jobs import apply, fail_job
from app.services.reference_photo import check_reference_photo, step_action_for
from app.workers.broker import queue
from billiard.exceptions import SoftTimeLimitExceeded


def current(db, owner, job_id, attempt, execution_id=None):
    job = read(db, "job", owner, job_id)
    if job["attempt"] != attempt or job["status"] not in ("queued", "processing"):
        return None, None
    if execution_id is not None and job.get("execution_id") != execution_id:
        return None, None
    s = read(db, "session", owner, job["session_id"]) if job["session_id"] else None
    if time.time() >= job["deadline"]:
        fail_job(
            db,
            owner,
            s,
            job,
            "PLAN_TIMEOUT" if job["type"] in ("plan", "menu_plan") else "ANALYSIS_TIMEOUT",
        )
        write_session(db, owner, s)
        return None, None
    return s, job


def recognize_ingredients(data):
    # This path is enabled only on workers provisioned with the recognition module.
    from agent.entrypoints import run_ingredient_recognition
    from agent.recognition.errors import RecognitionPermanentError

    try:
        result = run_ingredient_recognition(
            {key: data[key] for key in ("image_ref", "job_id", "session_id", "task_id")}
        )
    except RecognitionPermanentError as exc:
        if exc.retryable:
            raise
        raise Failure(500, exc.code, exc.message) from None
    return IngredientRecognitionOutput.model_validate(result)


def recognize_dish(data):
    from agent.recognition.dish import recognize_dish as observe_dish
    from agent.recognition.errors import RecognitionPermanentError
    from agent.recognition.vision import configured_provider
    from app.services.text_recognition import recognize_menu

    try:
        provider = configured_provider()
        flow = recognize_menu(
            {"kind": "DISH_PHOTO", "image_ref": data["image_ref"]},
            dish_observer=lambda ref: observe_dish(ref, provider=provider),
        )
    except RecognitionPermanentError as exc:
        if exc.retryable:
            raise
        raise Failure(500, exc.code, exc.message) from None
    observation = flow["dish_observation"]
    if flow["decision"] == "COMPONENT_DISHES":
        found = flow["component_lookup"]["candidates"]
    elif flow["decision"] == "DB_MATCH":
        source = flow["menu_source"]
        found = source["db_candidates"]
    else:
        found = []
    candidates = [{
        "recipe_id": c["recipe_id"],
        "title": c.get("title") or c.get("menu_name"),
        "menu_name": c.get("menu_name") or c.get("title"),
        "recipe_version": c.get("recipe_version", (flow.get("menu_source") or {}).get("recipe_version")),
    } for c in found][:10]
    return MenuResult(
        source=provider.provider,
        detected_ingredients=[],
        recipe_ids=[c["recipe_id"] for c in candidates],
        next_action={
            "identified": "confirm_menu", "retake": "retake", "unclear": "search_by_name",
        }[observation["status"]],
        dish_name=observation["dish_name"],
        retake=observation["retake"],
        candidates=candidates,
        decision=flow["decision"],
        menu=flow["menu"],
        decision_reason=flow["decision_reason"],
    )


def recognize_link(data):
    from agent.entrypoints import run_video_link_recognition
    from agent.recognition.video_link import VideoLinkError

    try:
        # R04: the same single Gemini call also extracts the video's own recipe.
        found = run_video_link_recognition({"url": data["url"]}, extract_recipe=True)
    except VideoLinkError as exc:
        logging.getLogger(__name__).warning("Video link recognition failed code=%s calls=%s", exc.code, exc.api_counts)
        message = "유튜브 요리 영상 링크만 분석할 수 있어요." if exc.code in {
            "VIDEO_UNSUPPORTED", "INVALID_VIDEO_URL"} else "영상에서 메뉴를 확인하지 못했어요. 다른 링크로 다시 시도해 주세요."
        raise Failure(422, exc.code, message) from None
    lookup = found["db_lookup"]
    candidates = [{"recipe_id": c["recipe_id"], "title": c.get("menu_name"), "menu_name": c.get("menu_name"),
                   "recipe_version": c.get("recipe_version")}
                  for c in lookup.get("candidates", []) if c.get("recipe_id")][:10]
    recipe = found.get("video_recipe") or {}
    source = recipe.get("planning_source")
    return MenuResult(
        source="gemini-video", detected_ingredients=[], recipe_ids=[c["recipe_id"] for c in candidates],
        next_action="confirm_menu" if candidates or source else "search_by_name",
        dish_name=found["identity"]["menu_name"],
        candidates=candidates, lookup_basis=lookup.get("lookup_basis") if candidates else None,
        notice=found["notice"], video_recipe=video_recipe_preview(recipe) if "video_recipe" in found else None,
    ), source


def video_recipe_preview(recipe):
    """What the app shows of the video's own recipe (R04). No amount is added: an empty amount_text means
    the video did not state it."""
    source = recipe.get("planning_source")
    issues = [str(i) for i in (recipe.get("report") or {}).get("issues") or []][:10]
    if not source:
        return VideoRecipePreview(found=False, issues=issues)
    meta = source.get("source") or {}
    times = {t.get("seq"): t for t in meta.get("step_times") or []}
    return VideoRecipePreview(
        origin=recipe.get("origin"), found=True, title=source.get("title"), base_servings=source.get("base_servings"),
        source_url=meta.get("url"), source_title=meta.get("page_title"),
        ingredients=[{"name": i["name"], "amount_text": i.get("amount_text") or ""}
                     for i in source.get("ingredients") or [] if i.get("name")],
        steps=[{"seq": st["seq"], "instruction": st["instruction"],
                "video_start_sec": (times.get(st["seq"]) or {}).get("video_start_sec"),
                "video_end_sec": (times.get(st["seq"]) or {}).get("video_end_sec")}
               for st in source.get("steps") or [] if st.get("instruction")],
        issues=issues,
    )


def run_menu_plan(data):
    """Agent menu-plan-preview/v1 (same steps as agent.entrypoints.run_menu_plan_preview), also returning
    the resolved recipe source so an external snapshot can be kept for the user (REVIEW-R03)."""
    from agent.recognition.app_planning import MenuPlanRequest as AgentMenuPlanRequest, summarize
    from agent.recognition.menu_plan import plan_menu

    request = AgentMenuPlanRequest.model_validate(data)
    out = plan_menu(request.menu, request.servings, allow_external=request.allow_external)
    return summarize(request.menu, request.servings, out), out.get("planning_source")


def menu_plan_preview(data):
    if not config.AGENT_MENU_PLANNING:
        raise Failure(503, "FEATURE_DISABLED", "메뉴 조리 계획 미리보기가 꺼져 있어요.")
    preview, source = run_menu_plan(data)
    return MenuPlanPreview.model_validate(preview), source


def reference_plan(recipe_id):
    from app.repositories.catalog import recipe_by_id

    recipe = recipe_by_id(recipe_id)
    if recipe is None:
        raise Failure(404, "NOT_FOUND", "조리 순서가 있는 기준 레시피를 찾지 못했어요.")
    steps = []
    for index, step in enumerate(recipe["steps"], start=1):
        if not isinstance(step, dict) or not isinstance(step.get("instruction"), str):
            continue
        instruction = step["instruction"].strip()
        if instruction:
            sequence = step.get("seq")
            steps.append((sequence if isinstance(sequence, int) else index, instruction))
    if not steps:
        raise Failure(422, "PLAN_RULE_MISSING", "기준 레시피의 조리 순서를 확인해 주세요.")
    steps.sort(key=lambda step: step[0])
    return ReferencePlanOutput(
        recipe_title=recipe["title"],
        task_drafts=[Task(task_id=uid("task"), recipe_id=recipe_id, label=instruction,
                          photo_allowed=True)
                     for _, instruction in steps],
    )


@queue.task(name="oneshotcook.process", bind=True, max_retries=2)
def process(self, owner, job_id, attempt):
    execution_id = uid("exec")
    with transaction(owner=owner) as db:
        try:
            s, job = current(db, owner, job_id, attempt)
        except Failure as exc:
            if exc.code == "NOT_FOUND":  # Producer rolled back after broker delivery.
                return
            raise
        if not job or job.get("execution_expires_at", 0) > time.time():
            return
        plan = job["type"] in ("plan", "menu_plan")
        detailed = job["type"] == "plan" and job["input"].get("guide_mode") == "detailed"
        if detailed and job.get("detailed_invocation_reserved"):
            fail_job(db, owner, s, job, "PLAN_INTERRUPTED")
            write_session(db, owner, s)
            return
        if detailed:
            job["detailed_invocation_reserved"] = True
        job.update(
            status="processing",
            stage="loading_recipe" if plan else "photo_check",
            execution_id=execution_id,
            execution_expires_at=time.time() + (305 if plan or job["type"] == "video_link" else 60),
        )
        put(db, "job", owner, job_id, job)
    error_message = None
    try:
        agent = import_module(config.AGENT)
        data = {
            **job["input"],
            "session_id": job["session_id"],
            "job_id": job_id,
            "task_id": job["task_id"],
        }
        external_source = None
        if job["type"] == "video_link":
            from app.services import video_links
            result = video_links.analyze(owner, job["input"])
        elif job["type"] == "menu_plan":
            result, external_source = menu_plan_preview(job["input"])
        elif job["type"] == "menu_recognition":
            if data["kind"] == "ingredients_photo" and config.INGREDIENT_RECOGNITION_ENABLED:
                result = recognize_ingredients(data)
            elif data["kind"] == "dish_photo" and config.INGREDIENT_RECOGNITION_ENABLED:
                result = recognize_dish(data)
            elif data["kind"] == "link" and config.VIDEO_LINK_RECOGNITION_ENABLED:
                result, external_source = recognize_link(data)
            else:
                result = MenuResult.model_validate(agent.run_menu_recognition(data))
        elif plan and data.get("guide_mode") == "reference":
            result = reference_plan(data["recipe_ids"][0])
        elif detailed:
            result = detailed_planning.run(owner, data, job["deadline"] - time.time())
        elif plan and data["recipe_ids"] == [planning_preview.SAMPLE_RECIPE_ID]:
            result = PlanningPreview.model_validate(planning_preview.run(data))
        elif plan:
            result = PlanOutput.model_validate(
                agent.run_plan(AgentPlanInput.model_validate(data).model_dump(exclude={"auto_generate"}))
            )
        elif (
            s.get("guide_mode") == "reference"
            or s.get("cooking_engine") == "agent"
            or task_for(s, job["task_id"])["state"] == "done"
        ):
            task = task_for(s, job["task_id"])
            title = s.get("recipe_title")
            if not title:
                recipes = s.get("planning_result", {}).get("plan", {}).get("recipes", [])
                title = next(
                    (recipe.get("title") for recipe in recipes if recipe.get("recipe_id") == task["recipe_id"]),
                    None,
                )
            result = check_reference_photo(
                AgentPhotoInput.model_validate(data), title or task["recipe_id"], task["label"],
                step_action=step_action_for(s, task["task_id"]),
            )
        else:
            data = AgentPhotoInput.model_validate(data).model_dump()
            call = (
                agent.resume_photo_check
                if data.get("resume")
                else agent.run_photo_check
            )
            result = PhotoOutput.model_validate(call(data))
        with transaction(owner=owner) as db:
            s, job = current(db, owner, job_id, attempt, execution_id)
            if job:
                job.pop("execution_id", None)
                job.pop("execution_expires_at", None)
                if external_source and (job["type"] == "menu_recognition"
                                        or (job["type"] == "menu_plan" and result.origin == "external")):
                    # The web or video recipe the user saw, kept as their own snapshot (never in the catalog).
                    try:
                        saved = external_recipes.save(db, owner, external_source)
                        result = result.model_copy(update={"external_recipe_id": saved["recipe_id"]})
                    except Failure as exc:
                        # The preview stays readable; only starting from this snapshot is not offered.
                        logging.getLogger(__name__).warning("External recipe not stored code=%s", exc.code)
                    except (TypeError, ValueError) as exc:
                        # A snapshot that cannot be stored must not turn a finished preview into a failed job.
                        logging.getLogger(__name__).error("External recipe not stored error=%s", type(exc).__name__)
                if job["type"] == "video_link":
                    from app.services import video_links
                    summary = VideoLinkResult.model_validate(video_links.store(db, owner, job, result))
                    job.update(status="completed", stage=None, result=summary.model_dump())
                    put(db, "job", owner, job_id, job)
                elif job["type"] in ("menu_recognition", "menu_plan"):
                    job.update(
                        status="completed", stage=None, result=result.model_dump()
                    )
                    put(db, "job", owner, job_id, job)
                else:
                    apply(db, owner, s, job, result.model_dump())
        if job and job["type"] == "plan" and s is not None:
            from app.services import step_image_jobs
            if step_image_jobs.pending(s):
                step_image_jobs.kick(owner, s["session_id"])  # after commit: the image worker reads the stored plan
        return
    except (TimeoutError, ConnectionError, SoftTimeLimitExceeded) as exc:
        if not detailed and self.request.retries < 2 and time.time() + 2 < job["deadline"]:
            with transaction(owner=owner) as db:
                _, pending = current(db, owner, job_id, attempt, execution_id)
                if pending is None:
                    return
                pending.pop("execution_id", None)
                pending.pop("execution_expires_at", None)
                pending.update(status="queued", stage=None)
                put(db, "job", owner, job_id, pending)
            raise self.retry(exc=exc, countdown=1 + self.request.retries)
        code = getattr(exc, "code", None) or ("PLAN_TIMEOUT" if plan else "ANALYSIS_TIMEOUT")
    except Failure as exc:
        code = exc.code
        error_message = exc.message
    except Exception as exc:
        logging.getLogger(__name__).error(
            "Agent integration failed job=%s type=%s", job_id, type(exc).__name__
        )
        code = "AGENT_CONTRACT_ERROR"
    with transaction(owner=owner) as db:
        s, job = current(db, owner, job_id, attempt, execution_id)
        if job:
            fail_job(db, owner, s, job, code, message=error_message)
            write_session(db, owner, s)
