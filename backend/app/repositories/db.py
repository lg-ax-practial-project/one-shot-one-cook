import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from app.core import config


STORAGE_ERRORS = (sqlite3.Error, psycopg.Error, OSError)


def query(db, statement, params):
    """Runtime SQL uses ? exclusively for positional parameters."""
    if isinstance(db, psycopg.Connection):
        statement = statement.replace("?", "%s")
    return db.execute(statement, params)


def ensure_owner(db, owner):
    if isinstance(db, psycopg.Connection):
        db.execute(
            "INSERT INTO oneshot.users(user_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (owner,),
        )


def decode(data):
    return json.loads(data) if isinstance(data, str) else data


@contextmanager
def postgres_transaction(write, owner):
    if not config.DATABASE_URL:
        raise psycopg.OperationalError("PostgreSQL runtime requires DATABASE_URL")
    dsn = config.DATABASE_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(dsn, connect_timeout=3, row_factory=dict_row) as db:
        if not write:
            db.read_only = True
            db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        db.execute("SET LOCAL search_path = pg_catalog, oneshot")
        db.execute("SET LOCAL lock_timeout = '12s'")
        if write:
            # All writers share a maintenance barrier. Serialize read/modify/write
            # per owner, including creation where there is no row to lock yet.
            if owner is None:
                db.execute("SELECT pg_advisory_xact_lock(72101, 0)")
            else:
                db.execute("SELECT pg_advisory_xact_lock_shared(72101, 0)")
                db.execute("SELECT pg_advisory_xact_lock(72102, hashtext(%s))", (owner,))
        yield db


def uid(prefix):
    return f"{prefix}_{uuid4().hex}"


def now():
    return datetime.now(UTC).isoformat()


@contextmanager
def transaction(write=True, *, owner=None):
    if config.RECORDS_BACKEND == "postgresql":
        with postgres_transaction(write, owner) as db:
            yield db
        return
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
    if config.RECORDS_BACKEND == "postgresql":
        with transaction(False) as db:
            check_storage(db)
        return
    with transaction() as db:
        db.execute("CREATE TABLE IF NOT EXISTS users(user_id TEXT PRIMARY KEY)")
        db.execute("""CREATE TABLE IF NOT EXISTS social_accounts(
            provider TEXT NOT NULL, provider_subject TEXT NOT NULL,
            user_id TEXT NOT NULL REFERENCES users(user_id),
            PRIMARY KEY(provider,provider_subject), UNIQUE(user_id,provider))""")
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


def check_storage(db):
    db.execute("""SELECT r.data, g.digest, o.rowid, p.body
                  FROM records r, guest_tokens g, outbox o, receipts p LIMIT 0""")


class Failure(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def demand(ok, code="INVALID_STATE", message="현재 상태를 확인해 주세요.", status=409):
    if not ok:
        raise Failure(status, code, message)


def find(db, kind, owner, key):
    row = query(
        db,
        "SELECT data FROM records WHERE kind=? AND owner=? AND id=?", (kind, owner, key)
    ).fetchone()
    return decode(row["data"]) if row is not None else None


def read(db, kind, owner, key):
    value = find(db, kind, owner, key)
    demand(value is not None, "NOT_FOUND", "요청한 기록을 찾을 수 없어요.", 404)
    return value


def put(db, kind, owner, key, value):
    if kind == "job":
        value["updated_at"] = now()
    ensure_owner(db, owner)
    query(
        db,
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
