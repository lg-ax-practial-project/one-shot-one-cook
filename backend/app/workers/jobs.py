import logging
import time
from importlib import import_module

from app.core import config
from app.repositories.db import Failure, put, read, transaction, write_session
from app.schemas.contracts import (
    AgentPhotoInput,
    AgentPlanInput,
    MenuResult,
    PhotoOutput,
    PlanOutput,
)
from app.services.jobs import apply, fail_job
from app.workers.broker import queue
from billiard.exceptions import SoftTimeLimitExceeded


def current(db, owner, job_id, attempt):
    job = read(db, "job", owner, job_id)
    if job["attempt"] != attempt or job["status"] not in ("queued", "processing"):
        return None, None
    s = read(db, "session", owner, job["session_id"]) if job["session_id"] else None
    if time.time() >= job["deadline"]:
        fail_job(
            db,
            owner,
            s,
            job,
            "PLAN_TIMEOUT" if job["type"] == "plan" else "ANALYSIS_TIMEOUT",
        )
        write_session(db, owner, s)
        return None, None
    return s, job


@queue.task(name="oneshotcook.process", bind=True, max_retries=2)
def process(self, owner, job_id, attempt):
    with transaction() as db:
        try:
            s, job = current(db, owner, job_id, attempt)
        except Failure as exc:
            if exc.code == "NOT_FOUND":  # Producer rolled back after broker delivery.
                return
            raise
        if not job:
            return
        plan = job["type"] == "plan"
        job.update(
            status="processing", stage="loading_recipe" if plan else "photo_check"
        )
        put(db, "job", owner, job_id, job)
    try:
        agent = import_module(config.AGENT)
        data = {
            **job["input"],
            "session_id": job["session_id"],
            "job_id": job_id,
            "task_id": job["task_id"],
        }
        if job["type"] == "menu_recognition":
            result = MenuResult.model_validate(agent.run_menu_recognition(data))
        elif plan:
            result = PlanOutput.model_validate(
                agent.run_plan(AgentPlanInput.model_validate(data).model_dump())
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
            s, job = current(db, owner, job_id, attempt)
            if job:
                if job["type"] == "menu_recognition":
                    job.update(
                        status="completed", stage=None, result=result.model_dump()
                    )
                    put(db, "job", owner, job_id, job)
                else:
                    apply(db, owner, s, job, result.model_dump())
        return
    except (TimeoutError, ConnectionError, SoftTimeLimitExceeded) as exc:
        if self.request.retries < 2 and time.time() + 2 < job["deadline"]:
            raise self.retry(exc=exc, countdown=1 + self.request.retries)
        code = "PLAN_TIMEOUT" if plan else "ANALYSIS_TIMEOUT"
    except Failure as exc:
        code = exc.code
    except Exception as exc:
        logging.getLogger(__name__).error(
            "Agent integration failed job=%s type=%s", job_id, type(exc).__name__
        )
        code = "AGENT_CONTRACT_ERROR"
    with transaction() as db:
        s, job = current(db, owner, job_id, attempt)
        if job:
            fail_job(db, owner, s, job, code)
            write_session(db, owner, s)
