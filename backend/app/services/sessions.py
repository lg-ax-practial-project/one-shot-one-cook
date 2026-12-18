import time

from app.core import config
from app.repositories import external_recipes
from app.repositories.db import decode, demand, now, put, query, read, task_for, uid, write_session
from app.schemas.contracts import Session
from app.services.jobs import abandon, enqueue, schedule
from app.services.photos import save_photo
from app.services import agent_cooking
from app.services.planning_preview import SAMPLE_RECIPE_ID
from app.services.reference_photo import supports_photo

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
    external = [rid for rid in body.recipe_ids if external_recipes.is_external(rid)]
    if external:
        # REVIEW-R03: a web/video recipe the user saw is planned from their stored snapshot. It has no
        # reference steps in the catalog, so only the detailed (Agent Planning) guide can start from it.
        demand(detailed, "INVALID_INPUT", "웹·영상 레시피는 맞춤 조리 계획으로만 시작할 수 있어요.", 422)
        sources = [external_recipes.get(db, owner, rid) for rid in external]
    existing = query(
        db,
        """SELECT 1 FROM records WHERE kind='session' AND owner=?
        AND (data ->> 'state') IN ('planning','ready','cooking','plan_failed')""",
        (owner,),
    ).fetchone()
    demand(not existing, "ACTIVE_SESSION_EXISTS", "진행 중인 조리가 있어요.")
    if config.DATABASE_URL and (detailed or body.guide_mode == "reference"):
        from app.repositories.catalog import recipe_replacements

        replacements = recipe_replacements([rid for rid in body.recipe_ids if rid not in external])
        demand(all(replacements.values()), "RECIPE_RETIRED",
               "이 레시피의 새 버전이 없어요. 메뉴를 다시 선택해 주세요.", 409)
        if replacements:
            recipe_ids = [replacements.get(rid, rid) for rid in body.recipe_ids]
            demand(len(set(recipe_ids)) == len(recipe_ids), "INVALID_INPUT",
                   "같은 레시피가 선택됐어요. 메뉴를 다시 선택해 주세요.", 422)
            body = body.model_copy(update={
                "recipe_ids": recipe_ids,
                "preferences": {replacements.get(rid, rid): pref for rid, pref in body.preferences.items()},
                "base_servings": {
                    rid: value for rid, value in (body.base_servings or {}).items() if rid not in replacements
                } or None,
            })
    s = Session(
        session_id=uid("ses"),
        state="planning",
        plan_version=0,
        recipe_ids=body.recipe_ids,
        guide_mode=body.guide_mode,
    ).model_dump()
    if external:
        # Shown with the plan and kept in the record: the source is not a reviewed catalog recipe.
        s["external_sources"] = [{
            key: source[key] for key in ("recipe_id", "recipe_version", "origin", "title", "source_url",
                                         "source_title", "retrieved_at", "snapshot_sha256", "human_reviewed")
        } for source in sources]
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


def answer_step_question(session, body, provider=None):
    """Read-only answer from the Cooking Agent (app.services.cooking_questions); never writes the session."""
    from app.services import cooking_questions

    return cooking_questions.answer(session, body, provider=provider)


def start(db, owner, s, body):
    version(s, body.plan_version)
    if s.get("cooking_engine") == agent_cooking.ENGINE:
        agent_cooking.start(s)
        write_session(db, owner, s)
        return s
    demand(s.get("guide_mode") != "detailed", "PLAN_NOT_EXECUTABLE",
           "상세 계획은 조회만 할 수 있어요.", 409)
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
    for key in ("planning_result", "cooking_engine", "cooking", "_cooking"):
        s.pop(key, None)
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
    demand(s.get("cooking_engine") != agent_cooking.ENGINE or agent_cooking.photo_allowed(s, task_id), "PHOTO_CHECK_UNAVAILABLE",
           "이 조리 계획에는 아직 사진 확인을 연결하지 않았어요. 직접 확인한 뒤 진행해 주세요.")
    task = task_for(s, task_id)
    demand(s.get("guide_mode") != "reference" or supports_photo(task["label"]), "PHOTO_CHECK_UNAVAILABLE",
           "이 단계에서는 사진으로 상태를 확인할 수 없어요.")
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
    if s.get("cooking_engine") == agent_cooking.ENGINE and body.type == "timer_elapsed":
        agent_cooking.timer_elapsed(s, body)
        write_session(db, owner, s)
        return s
    demand(body.type != "timer_elapsed", "EVENT_NOT_SUPPORTED", "이 조리 방식에서 지원하지 않는 요청이에요.")
    if s.get("cooking_engine") == agent_cooking.ENGINE and body.type != "photo_result_acknowledged":
        demand(body.type == "task_completed", "EVENT_NOT_SUPPORTED", "이 조리 방식에서 지원하지 않는 요청이에요.")
        agent_cooking.complete(s, body)
        for key in list(s["active_jobs"]):
            job = read(db, "job", owner, key)
            if job["task_id"] == body.task_id:
                abandon(db, owner, s, job)
        write_session(db, owner, s)
        return s
    task = task_for(s, body.task_id)
    demand(task["state"] == "active")
    if body.type == "task_completed":
        demand(s["hold"] == "none")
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
        and all(t["state"] == "done" for t in s["tasks"])
        and (s.get("cooking_engine") != agent_cooking.ENGINE or agent_cooking.finished(s)),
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


def delete_saved(db, owner, session_id):
    """The user removes one saved dish from their history. The session, its jobs (plan, photo, video link
    results), queued deliveries and stored replies for that session are erased from the DB, not hidden.
    Saved web/video recipes are a separate list and stay until the user deletes them there."""
    s = read(db, "session", owner, session_id)
    demand(s["state"] == "saved", "SESSION_NOT_SAVED", "저장한 요리만 지울 수 있어요.")
    rows = query(
        db,
        """SELECT data FROM records WHERE kind='job' AND owner=?
        AND ((data ->> 'session_id')=? OR (data -> 'input' ->> 'session_id')=?)""",
        (owner, session_id, session_id),
    ).fetchall()
    jobs = [decode(row["data"]) for row in rows]
    demand(
        not any(j["status"] in ("queued", "processing", "waiting_input") for j in jobs),
        "SESSION_JOB_ACTIVE",
        "아직 처리 중인 작업이 있어요. 잠시 후 다시 지워 주세요.",
    )
    for job in jobs:
        query(db, "DELETE FROM outbox WHERE job=?", (job["job_id"],))
        query(db, "DELETE FROM records WHERE kind='job' AND owner=? AND id=?", (owner, job["job_id"]))
    # Stored replies (Idempotency-Key, event ids) under this session's paths repeat its contents.
    escaped = session_id.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    for pattern in (f"%/v1/sessions/{escaped}", f"%/v1/sessions/{escaped}/%"):
        query(db, "DELETE FROM receipts WHERE owner=? AND scope LIKE ? ESCAPE '\\'", (owner, pattern))
    query(db, "DELETE FROM records WHERE kind='session' AND owner=? AND id=?", (owner, session_id))
    return {"session_id": session_id, "deleted": True}
