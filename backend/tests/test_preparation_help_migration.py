import importlib.util
from pathlib import Path

import pytest


def test_existing_table_adoption_preserves_data_and_rejects_drift(runtime_database, monkeypatch):
    if not runtime_database:
        pytest.skip("Requires a disposable local PostgreSQL database")
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, text

    path = Path(__file__).resolve().parents[1] / "migrations/versions/0006_preparation_help.py"
    spec = importlib.util.spec_from_file_location("help_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine(runtime_database)
    try:
        with engine.begin() as conn:
            monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
            conn.execute(text("""INSERT INTO oneshot.preparation_help
                (help_id,category,title,description,source)
                VALUES ('migration-test','common','test','preserve me','{}')"""))
            migration.upgrade()
            assert conn.execute(text("SELECT description FROM oneshot.preparation_help")).scalar() == "preserve me"
            with conn.begin_nested() as savepoint:
                conn.execute(text("ALTER TABLE oneshot.preparation_help ALTER COLUMN status DROP NOT NULL"))
                with pytest.raises(RuntimeError, match="column definition differs: status"):
                    migration.upgrade()
                savepoint.rollback()
            migration.validate_table(conn)
            with pytest.raises(RuntimeError, match="forward-only"):
                migration.downgrade()
    finally:
        engine.dispose()
