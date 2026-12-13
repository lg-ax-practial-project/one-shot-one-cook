import sqlite3

import psycopg
import pytest

from app.core import config
from app.repositories import user_appliances
from app.repositories.db import initialize, put, read, transaction
# The runtime Docker image omits offline migration scripts.
migrate = pytest.importorskip("scripts.migrate_runtime_records").migrate


def test_appliance_and_request_share_one_transaction(runtime_database):
    if not runtime_database:
        pytest.skip("Requires a disposable PostgreSQL database")
    with transaction() as db:
        db.execute("""INSERT INTO oneshot.appliance_specs
                   (model_code, brand, display_name, appliance_type, capabilities, source)
                   VALUES ('TEST01','TEST','test','oven','{}','{}')""")
    with pytest.raises(RuntimeError, match="abort"):
        with transaction(owner="owner") as db:
            user_appliances.register("owner", "TEST01", db=db)
            raise RuntimeError("abort")
    assert user_appliances.list_for("owner") == []
    with transaction(owner="owner") as db:
        code, item = user_appliances.register("owner", "TEST01", db=db)
    assert code == 201
    assert user_appliances.list_for("owner")[0]["appliance_id"] == item["appliance_id"]


def test_migration_refuses_unfinished_work(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    monkeypatch.setattr(config, "RECORDS_BACKEND", "sqlite")
    initialize()
    with transaction() as db:
        put(db, "job", "example", "in_flight", {"status": "processing"})
    with pytest.raises(ValueError, match="outstanding jobs"):
        migrate(tmp_path / "backend.sqlite3", apply=True)


def test_copy_preserves_owners_and_rejects_overwrites(runtime_database, tmp_path, monkeypatch):
    if not runtime_database:
        pytest.skip("Set RECORDS_TEST_DATABASE_URL to test PostgreSQL migration")
    source = tmp_path / "backend.sqlite3"
    with monkeypatch.context() as env:
        env.setattr(config, "DATA", tmp_path)
        env.setattr(config, "RECORDS_BACKEND", "sqlite")
        initialize()
        with transaction() as db:
            for owner in ("one", "two"):
                put(db, "session", owner, "same", {"state": "saved", "label": owner})
            db.execute("INSERT INTO guest_tokens VALUES ('example', 'one', 1, 2)")
            db.execute("INSERT INTO receipts VALUES ('one','create','key','digest',201,'{}',1)")
            put(db, "session", "two", "first", {"state": "ready"})
            put(db, "session", "two", "second", {"state": "cooking"})

    with pytest.raises(psycopg.errors.UniqueViolation):
        migrate(source, apply=True)
    with transaction(False) as db:
        assert not db.execute("SELECT 1 FROM records").fetchone()
    with sqlite3.connect(source) as db:
        db.execute("DELETE FROM records WHERE id='second'")
    assert migrate(source)[0] == "preview"
    assert migrate(source, apply=True)[0] == "copied and verified"
    assert migrate(source, apply=True)[0] == "already verified"
    with transaction(False) as db:
        for owner in ("one", "two"):
            assert read(db, "session", owner, "same")["label"] == owner
        assert db.execute("SELECT code FROM receipts").fetchone()["code"] == 201
        assert db.execute("SELECT expires FROM guest_tokens").fetchone()["expires"] == 2
    with transaction(owner="one") as db:
        put(db, "session", "one", "same", {"state": "saved", "label": "new"})
    with pytest.raises(ValueError, match="Data mismatch"):
        migrate(source, apply=True)
