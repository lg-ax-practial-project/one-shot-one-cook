import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from app.core import config


def uid(prefix):
    return f"{prefix}_{uuid4().hex}"


def now():
    return datetime.now(UTC).isoformat()


@contextmanager
def transaction(write=True):
    config.DATA.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.DATA / "backend.sqlite3", timeout=12)
    db.row_factory = sqlite3.Row
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()


def initialize():
    with transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS guest_tokens(
            digest TEXT PRIMARY KEY, owner TEXT NOT NULL, issued INTEGER NOT NULL,
            expires INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS outbox(
            job TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL, attempt INTEGER NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS records(
            kind TEXT, owner TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY(kind,owner,id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS receipts(
            owner TEXT, scope TEXT, key TEXT, digest TEXT, code INTEGER, body TEXT, created REAL,
            PRIMARY KEY(owner,scope,key))""")


class Failure(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def demand(ok, code="INVALID_STATE", message="현재 상태를 확인해 주세요.", status=409):
    if not ok:
        raise Failure(status, code, message)


def find(db, kind, owner, key):
    row = db.execute(
        "SELECT data FROM records WHERE kind=? AND owner=? AND id=?", (kind, owner, key)
    ).fetchone()
    return json.loads(row[0]) if row is not None else None


def read(db, kind, owner, key):
    value = find(db, kind, owner, key)
    demand(value is not None, "NOT_FOUND", "요청한 기록을 찾을 수 없어요.", 404)
    return value


def put(db, kind, owner, key, value):
    if kind == "job":
        value["updated_at"] = now()
    db.execute(
        """INSERT INTO records VALUES (?,?,?,?) ON CONFLICT(kind,owner,id)
        DO UPDATE SET data=excluded.data""",
        (kind, owner, key, json.dumps(value, ensure_ascii=False)),
    )


def write_session(db, owner, session, bump=True):
    if session is None:
        return
    if bump:
        session["plan_version"] += 1
    put(db, "session", owner, session["session_id"], session)


def task_for(session, task_id):
    for task in session["tasks"]:
        if task["task_id"] == task_id:
            return task
    raise Failure(404, "NOT_FOUND", "해당 조리 단계를 찾을 수 없어요.")
