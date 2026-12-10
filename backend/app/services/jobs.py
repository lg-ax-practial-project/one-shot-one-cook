import time

from app.repositories.db import demand, put, read, task_for, uid, write_session
from app.schemas.contracts import Job, Task
from app.services import generated_cooking


def schedule(db, owner, job):
    db.execute(
        "INSERT OR REPLACE INTO outbox VALUES (?,?,?,?)",
        (job["job_id"], owner, job["type"], job["attempt"]),
    )


def enqueue(db, owner, s, kind, data, task_id=None):
    job_id = uid("job")
    public = Job(
        job_id=job_id,
        plan_version=s["plan_version"] if s else None,
        session_id=s["session_id"] if s else None,
        task_id=task_id,
        type=kind,
        status="queued",
    ).model_dump()
    job = {
        **public,
        "input": data,
        "attempt": 0,
        "deadline": time.time() + (300 if kind in ("plan", "menu_plan") else 90),
    }
    put(db, "job", owner, job_id, job)
    if s is not None:
        s["active_jobs"].append(job_id)
    schedule(db, owner, job)
    return job


def forget(s, job_id):
    if job_id in s["active_jobs"]:
        s["active_jobs"].remove(job_id)


def fail_job(db, owner, s, job, code, *, message=None):
    job.pop("execution_id", None)
    job.pop("execution_expires_at", None)
    job.update(
        status="failed",
        stage=None,
        error={"code": code, "message": message or "작업을 완료할 수 없어요.", "details": {}},
    )
    if s is None:
        put(db, "job", owner, job["job_id"], job)
        return
    forget(s, job["job_id"])
    if job["type"] == "plan" and s["state"] == "planning":
        s["state"] = "plan_failed"
    if job["type"] == "photo_check" and s["hold"] == "waiting_answer":
        others = [read(db, "job", owner, i) for i in s["active_jobs"]]
        if not any(
            j["status"] == "waiting_input"
            or (j["status"] in ("queued", "processing") and j["input"].get("resume"))
            for j in others
        ):
            s["hold"] = "none"
    put(db, "job", owner, job["job_id"], job)


def abandon(db, owner, s, job):
    if job["status"] in ("queued", "processing", "waiting_input"):
        fail_job(db, owner, s, job, "STALE_JOB")
    else:
        forget(s, job["job_id"])


def apply(db, owner, s, job, result):
    if job["type"] == "plan":
        demand(s["state"] == "planning", "STALE_JOB")
        if s.get("guide_mode") == "detailed":
            demand(result.get("contract_version") == "planning-3.0"
                   and result.get("start_allowed") is False, "AGENT_CONTRACT_ERROR")
            try:
                tasks = generated_cooking.adapt(result, s["recipe_ids"])
            except generated_cooking.NotExecutable as exc:
                # LIMITED/BLOCKED or unverifiable plans stay a read-only preview.
                result = {**result, "execution_block_code": exc.code}
                s.update(state="plan_failed", tasks=[], planning_result=result)
            else:
                titles = generated_cooking.recipe_titles(result)
                result = {**result, "start_allowed": True, "execution_block_code": None}
                s.update(state="ready", tasks=tasks, planning_result=result, recipe_titles=titles,
                         recipe_title=titles.get(s["recipe_ids"][0]) if len(s["recipe_ids"]) == 1 else None)
        elif result.get("contract_version") == "planning-3.0":
            s.update(state="plan_failed", tasks=[])
        elif s.get("guide_mode") == "reference":
            s.update(state="ready", tasks=result["task_drafts"], recipe_title=result["recipe_title"])
        else:
            expected = s["recipe_ids"]
            demand(
                set(t["recipe_id"] for t in result["task_drafts"]) == set(expected),
                "AGENT_CONTRACT_ERROR",
            )
            s["tasks"] = [
                Task(task_id=uid("task"), **draft).model_dump()
                for draft in result["task_drafts"]
            ]
            s["state"] = "ready"
        forget(s, job["job_id"])
        status = "completed"
    else:
        task = task_for(s, job["task_id"])
        demand(
            s["state"] == "cooking"
            and task["state"] == "active"
            and job["job_id"] in s["active_jobs"]
            and task["task_revision"] == job["input"]["task_revision"],
            "STALE_JOB",
        )
        status = result["status"]
        if status == "waiting_input":
            s["hold"] = "waiting_answer"
        elif job["input"].get("resume"):
            s["hold"] = "none"
    job.update(status=status, stage=None, result=result)
    job["plan_version"] = s["plan_version"] + 1
    put(db, "job", owner, job["job_id"], job)
    write_session(db, owner, s)
