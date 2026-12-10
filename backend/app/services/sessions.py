import time

from app.core import config
from app.repositories.db import Failure, demand, now, put, read, task_for, uid, write_session
from app.schemas.contracts import Session
from app.services import generated_cooking
from app.services.jobs import abandon, enqueue, schedule
from app.services.photos import save_photo
from app.services.planning_preview import SAMPLE_RECIPE_ID

RECIPES = {"rcp_curry_v1": "카레", "rcp_karaage_v1": "치킨 가라아게"}
APPLIANCES = {"app_ind_01", "app_oven_01"}


def create(db, owner, body):
    detailed = body.guide_mode == "detailed"
    if detailed:
        demand(config.DETAILED_PLANNING_ENABLED, "PLANNING_DISABLED", "상세 조리 계획을 사용할 수 없어요.", 503)
    demand(
        body.guide_mode == "reference"
        or detailed
        or set(body.recipe_ids) <= RECIPES.keys()
        or (config.PLANNING_FIXTURE and body.recipe_ids == [SAMPLE_RECIPE_ID]),
        "PLAN_RULE_MISSING",
        "지원할 테스트 메뉴를 선택해 주세요.",
        422,
    )
    if not detailed:
        demand(
            set(body.appliance_ids) <= demo_appliances(owner),
            "NOT_FOUND",
            "등록한 가전을 확인해 주세요.",
            404,
        )
    existing = db.execute(
        """SELECT 1 FROM records WHERE kind='session' AND owner=?
        AND json_extract(data,'$.state') IN ('planning','ready','cooking','plan_failed')""",
        (owner,),
    ).fetchone()
    demand(not existing, "ACTIVE_SESSION_EXISTS", "진행 중인 조리가 있어요.")
    s = Session(
        session_id=uid("ses"),
        state="planning",
        plan_version=0,
        recipe_ids=body.recipe_ids,
        guide_mode=body.guide_mode,
    ).model_dump()
    s["_plan_input"] = body.model_dump(exclude_none=True)
    if not body.auto_generate:
        s["_plan_input"].pop("auto_generate")
    job = enqueue(db, owner, s, "plan", s["_plan_input"])
    write_session(db, owner, s, False)
    return {
        "session_id": s["session_id"],
        "job_id": job["job_id"],
        "state": "planning",
        "plan_version": 0,
    }


def demo_appliances(owner):
    if owner == "user_demo_01" or (config.ENV == "dev" and owner.startswith("guest_")):
        return APPLIANCES
    return set()


def version(s, value):
    demand(
        s["plan_version"] == value,
        "VERSION_CONFLICT",
        "최신 조리 상태를 다시 불러와 주세요.",
    )


def answer_step_question(session, body):
    selected = task_for(session, body.task_id) if body.task_id else None
    if session["state"] != "cooking":
        return {"answer": "조리를 시작한 뒤 현재 단계나 다음 단계를 물어봐 주세요."}
    question = "".join(body.question.split())
    if "다음" in question:
        pending = next((step for step in session["tasks"] if step["state"] == "pending"), None)
        return {"answer": pending["label"] if pending else "남은 단계가 없어요."}
    if any(word in question for word in ("지금", "현재", "이번단계", "다시말")):
        active = selected or next(
            (step for step in session["tasks"] if step["state"] == "active"), None
        )
        return {"answer": active["label"] if active else "진행 중인 단계가 없어요."}
    return {"answer": "현재 단계나 다음 단계에 대해 물어봐 주세요."}


def start(db, owner, s, body):
    version(s, body.plan_version)
    demand(s.get("guide_mode") != "detailed"
           or (s.get("planning_result") or {}).get("start_allowed") is True,
           "PLAN_NOT_EXECUTABLE", "상세 계획은 조회만 할 수 있어요.", 409)
    demand(s["state"] == "ready" and s["tasks"])
    s["state"] = "cooking"
    s["tasks"][0]["state"] = "active"
    write_session(db, owner, s)
    return s


def replan(db, owner, s, body):
    version(s, body.plan_version)
    demand(s["state"] in ("ready", "plan_failed"))
    demand(s.get("guide_mode") != "reference", "INVALID_INPUT",
           "기준 레시피는 원본 인분과 취향으로 안내해요.", 422)
    data = s["_plan_input"]
    if body.servings is not None:
        data["servings"] = body.servings
    if body.preferences is not None:
        demand(
            set(body.preferences) <= set(data["recipe_ids"]),
            "INVALID_INPUT",
            "선택한 메뉴를 확인해 주세요.",
            422,
        )
        data["preferences"].update(
            {k: v.model_dump() for k, v in body.preferences.items()}
        )
    s.update(state="planning", tasks=[])
    s.pop("planning_result", None)
    s["plan_version"] += 1
    job = enqueue(db, owner, s, "plan", data)
    write_session(db, owner, s, False)
    return {
        "session_id": s["session_id"],
        "state": "planning",
        "job_id": job["job_id"],
        "plan_version": s["plan_version"],
    }


def photo(db, owner, s, version_value, task_id, parent, data, scenario):
    version(s, version_value)
    task = task_for(s, task_id)
    demand(
        s["state"] == "cooking" and task["state"] == "active" and s["hold"] == "none"
    )
    previous = None
    for key in list(s["active_jobs"]):
        old = read(db, "job", owner, key)
        if old["task_id"] == task_id:
            previous = old
            abandon(db, owner, s, old)
    count = 0
    if parent:
        old = read(db, "job", owner, parent)
        demand(
            old["session_id"] == s["session_id"]
            and old["task_id"] == task_id
            and old["status"] == "completed"
            and (old["result"] or {}).get("next_action") == "RETAKE"
            and (not previous or previous["job_id"] == parent)
            and s.get("_last_photo", {}).get(task_id) == parent,
            "INVALID_RETAKE",
        )
        count = old["input"]["retakes"] + 1
    demand(count <= 2, "RETAKE_LIMIT", "추가 확인이 필요해요.")
    ref = save_photo(data)
    try:
        job = enqueue(
            db,
            owner,
            s,
            "photo_check",
            {
                "image_ref": ref,
                "scenario": scenario,
                "task_revision": task["task_revision"],
                "retakes": count,
            },
            task_id,
        )
        s.setdefault("_last_photo", {})[task_id] = job["job_id"]
        write_session(db, owner, s, False)
    except Exception:
        (config.DATA / ref).unlink(missing_ok=True)
        raise
    return {
        "session_id": s["session_id"],
        "job_id": job["job_id"],
        "plan_version": s["plan_version"],
    }


def event(db, owner, s, body):
    version(s, body.plan_version)
    demand(s["state"] == "cooking")
    task = task_for(s, body.task_id)
    demand(task["state"] == "active")
    if body.type == "task_completed":
        demand(s["hold"] == "none")
        problem = generated_cooking.check_measurement(task, body.measurement)
        if problem == "MEASUREMENT_REQUIRED":
            raise Failure(422, problem, "식품용 온도계로 잰 중심온도와 그 온도에서 유지한 시간을 입력해 주세요.")
        if problem == "SAFETY_MINIMUM_UNMET":
            rule = task["requirement"]
            raise Failure(
                422, problem,
                f"중심온도 {rule['minimum_c']:g}℃ 이상에서 {rule['hold_sec']}초 이상 유지해야 완료할 수 있어요. "
                "계속 가열한 뒤 다시 측정해 주세요.",
            )
        demand(problem is None, "INVALID_INPUT", "이 단계는 온도 측정값을 받지 않아요.", 422)
        if body.measurement is not None:
            task["measurement"] = {**body.measurement.model_dump(), "recorded_at": now()}
        for key in list(s["active_jobs"]):
            job = read(db, "job", owner, key)
            if job["task_id"] == body.task_id:
                abandon(db, owner, s, job)
        task["state"] = "done"
        task["task_revision"] += 1
        following = next((t for t in s["tasks"] if t["state"] == "pending"), None)
        if following:
            following["state"] = "active"
    else:
        job = read(db, "job", owner, body.job_id)
        demand(
            job["session_id"] == s["session_id"]
            and job["task_id"] == body.task_id
            and body.job_id in s["active_jobs"]
        )
        if body.type == "answer_submitted":
            demand(
                job["status"] == "waiting_input"
                and job["result"]["question"]["question_id"] == body.question_id
            )
            job["input"].update(
                resume=True, answer=body.answer, question_id=body.question_id
            )
            job.update(
                status="queued",
                stage=None,
                result=None,
                attempt=job["attempt"] + 1,
                deadline=time.time() + 90,
                plan_version=s["plan_version"] + 1,
            )
            put(db, "job", owner, body.job_id, job)
            schedule(db, owner, job)
        else:
            abandon(db, owner, s, job)
    write_session(db, owner, s)
    return s


def finish(db, owner, s, body):
    version(s, body.plan_version)
    demand(
        s["state"] == "cooking"
        and s["hold"] == "none"
        and all(t["state"] == "done" for t in s["tasks"]),
        "CONDITION_UNMET",
        "모든 테스트 단계를 먼저 완료해 주세요.",
    )
    s["state"] = "finished"
    write_session(db, owner, s)
    return s


def cancel(db, owner, s, body):
    version(s, body.plan_version)
    demand(s["state"] in {"planning", "plan_failed", "ready", "cooking"})
    for key in list(s["active_jobs"]):
        abandon(db, owner, s, read(db, "job", owner, key))
    s.update(state="cancelled", hold="none")
    write_session(db, owner, s)
    return {
        "session_id": s["session_id"],
        "state": s["state"],
        "plan_version": s["plan_version"],
        "notice": "가전은 직접 꺼 주세요.",
    }


def save(db, owner, s, body):
    demand(s["state"] in {"finished", "saved"})
    if s["state"] == "finished":
        version(s, body.plan_version)
        s.update(state="saved", saved_at=now())
        write_session(db, owner, s)
    return {k: s[k] for k in ("session_id", "state", "plan_version", "saved_at")}
