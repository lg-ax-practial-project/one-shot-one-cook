"""Keep runtime writes away from the user's configured catalog during pytest."""

import os
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture(scope="session")
def runtime_database():
    admin = os.getenv("RECORDS_TEST_DATABASE_URL")
    if not admin:
        yield None
        return

    import psycopg
    from alembic import command
    from alembic.config import Config
    from psycopg import sql
    from sqlalchemy.engine import make_url

    url = make_url(admin)
    if url.host not in {"127.0.0.1", "::1"} or url.query or url.database != "postgres":
        pytest.fail("Use a loopback PostgreSQL admin URL for the local postgres database")
    name = "records_test_" + uuid4().hex
    target = url.set(database=name, drivername="postgresql+psycopg").render_as_string(hide_password=False)
    with psycopg.connect(admin.replace("+psycopg", ""), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            root = Path(__file__).resolve().parents[1]
            cfg = Config(str(root / "alembic.ini"))
            cfg.set_main_option("script_location", str(root / "migrations"))
            with pytest.MonkeyPatch.context() as env:
                env.setenv("DATABASE_URL", target)
                command.upgrade(cfg, "head")
            yield target
        finally:
            conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture(autouse=True)
def isolated_runtime(runtime_database, monkeypatch):
    from app.core import config

    monkeypatch.setattr(config, "RECORDS_BACKEND", "sqlite")
    monkeypatch.setattr(config, "DATABASE_URL", "")
    if runtime_database:
        from app.repositories.db import transaction

        monkeypatch.setattr(config, "DATABASE_URL", runtime_database)
        monkeypatch.setattr(config, "RECORDS_BACKEND", "postgresql")
        with transaction() as db:
            db.execute("TRUNCATE oneshot.outbox, oneshot.records, oneshot.guest_tokens, oneshot.receipts")


@pytest.fixture(autouse=True)
def picture_queue(monkeypatch):
    """P0 TASK 3: no broker in tests. Records the step picture batches a request would queue."""
    from app.services import step_image_jobs

    calls = []
    monkeypatch.setattr(step_image_jobs, "kick",
                        lambda owner, session_id, countdown=0: calls.append((owner, session_id)) or True)
    return calls
