import time

from app.core import config
from app.repositories.db import decode, put, query, read, transaction, write_session
from app.services.jobs import fail_job, schedule
from app.workers.broker import publish


def dispatch():
    # A crash after publish can redeliver. Both attempts carry the same job and generation.
    with transaction(False) as db:
        rows = db.execute("SELECT * FROM outbox ORDER BY rowid LIMIT 32").fetchall()
    for row in rows:
        publish(row["owner"], row["job"], row["kind"], row["attempt"])
        with transaction(owner=row["owner"]) as db:
            query(
                db,
                "DELETE FROM outbox WHERE job=? AND attempt=?",
                (row["job"], row["attempt"]),
            )


def sweep():
    with transaction() as db:
        active = db.execute("""SELECT owner,data FROM records WHERE kind='job'
            AND (data ->> 'status') IN ('queued','processing','waiting_input')""")
        keep = set()
        for row in active.fetchall():
            job = decode(row["data"])
            if job["status"] != "waiting_input" and job["deadline"] <= time.time():
                session = (
                    read(db, "session", row["owner"], job["session_id"])
                    if job["session_id"]
                    else None
                )
                code = "PLAN_TIMEOUT" if job["type"] in ("plan", "menu_plan") else "ANALYSIS_TIMEOUT"
                fail_job(db, row["owner"], session, job, code)
                write_session(db, row["owner"], session)
                continue
            expires_at = job.get("execution_expires_at")
            if job["status"] == "processing" and expires_at and expires_at <= time.time():
                job.pop("execution_id", None)
                job.pop("execution_expires_at", None)
                job.update(status="queued", stage=None, attempt=job["attempt"] + 1)
                put(db, "job", row["owner"], job["job_id"], job)
                schedule(db, row["owner"], job)
            if job["input"].get("image_ref"):
                keep.add(job["input"]["image_ref"])
        for file in (config.DATA / "photos").glob("img_*.jpg"):
            if file.relative_to(config.DATA).as_posix() not in keep:
                file.unlink(missing_ok=True)
        query(
            db,
            "DELETE FROM receipts WHERE scope NOT LIKE ? AND created<=?",
            ("event:%", time.time() - 86400),
        )
