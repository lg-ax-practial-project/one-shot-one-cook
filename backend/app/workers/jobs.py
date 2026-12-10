import logging
import time
from importlib import import_module

from app.core import config
from app.repositories.db import Failure, put, read, task_for, transaction, uid, write_session
from app.schemas.contracts import (
    AgentPhotoInput,
    AgentPlanInput,
    IngredientRecognitionOutput,
    MenuPlanPreview,
    MenuResult,
    PhotoOutput,
    PlanOutput,
    PlanningPreview,
    ReferencePlanOutput,
    Task,
)
from app.services import detailed_planning, planning_preview
from app.services.jobs import apply, fail_job
from app.services.link_recognition import recognize_link
from app.services.reference_photo import check_reference_photo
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

    try:
        provider = configured_provider()
        observation = observe_dish(data["image_ref"], provider=provider)
    except RecognitionPermanentError as exc:
        if exc.retryable:
            raise
        raise Failure(500, exc.code, exc.message) from None
    return MenuResult(
        source=provider.provider,
        detected_ingredients=[],
        recipe_ids=[],
        next_action={
            "identified": "confirm_menu", "retake": "retake", "unclear": "search_by_name",
        }[observation.status],
        dish_name=observation.dish_name,
        retake=observation.retake,
    )


def menu_plan_preview(data):
    from agent.entrypoints import run_menu_plan_preview

    if not config.AGENT_MENU_PLANNING:
        raise Failure(503, "FEATURE_DISABLED", "메뉴 조리 계획 미리보기가 꺼져 있어요.")
    return MenuPlanPreview.model_validate(run_menu_plan_preview(data))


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
        task_drafts=[Task(task_id=uid("task"), recipe_id=recipe_id, label=instruction)
                     for _, instruction in steps],
    )


@queue.task(name="oneshotcook.process", bind=True, max_retries=2)
def process(self, owner, job_id, attempt):
    execution_id = uid("exec")
    with transaction() as db:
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
            execution_expires_at=time.time() + (305 if plan else 60),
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
        if job["type"] == "menu_plan":
            result = menu_plan_preview(job["input"])
        elif job["type"] == "menu_recognition":
            if data["kind"] == "ingredients_photo" and config.INGREDIENT_RECOGNITION_ENABLED:
                result = recognize_ingredients(data)
            elif data["kind"] == "dish_photo" and config.INGREDIENT_RECOGNITION_ENABLED:
                result = recognize_dish(data)
            elif data["kind"] == "link" and config.LINK_RECOGNITION_ENABLED:
                result = recognize_link(data)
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
        elif s.get("guide_mode") in ("reference", "detailed"):
            # Observation-only guidance: never certifies doneness, core temperature or safety.
            task = task_for(s, job["task_id"])
            title = (s.get("recipe_titles") or {}).get(task["recipe_id"]) or s.get("recipe_title") or ""
            result = check_reference_photo(
                AgentPhotoInput.model_validate(data), title, task["label"]
            )
        else:
            data = AgentPhotoInput.model_validate(data).model_dump()
            call = (
                agent.resume_photo_check
                if data.get("resume")
                else agent.run_photo_check
            )
            result = PhotoOutput.model_validate(call(data))
        with transaction() as db:
            s, job = current(db, owner, job_id, attempt, execution_id)
            if job:
                job.pop("execution_id", None)
                job.pop("execution_expires_at", None)
                if job["type"] in ("menu_recognition", "menu_plan"):
                    job.update(
                        status="completed", stage=None, result=result.model_dump()
                    )
                    put(db, "job", owner, job_id, job)
                else:
                    apply(db, owner, s, job, result.model_dump())
        return
    except (TimeoutError, ConnectionError, SoftTimeLimitExceeded) as exc:
        if not detailed and self.request.retries < 2 and time.time() + 2 < job["deadline"]:
            with transaction() as db:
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
    with transaction() as db:
        s, job = current(db, owner, job_id, attempt, execution_id)
        if job:
            fail_job(db, owner, s, job, code, message=error_message)
            write_session(db, owner, s)
