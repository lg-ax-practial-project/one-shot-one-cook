from contextlib import contextmanager
import json
import pytest

from agent.planning import run_planning
from agent.planning.repository import LiveRecipeRepository, read_recipe_files, curated_projection, CatalogUnavailable, read_planning_catalog


def test_parameter_binding(tmp_path):
    calls = []
    class Connection:
        def execute(self, sql, params):
            calls.append((sql, params))
            return self
        def fetchone(self):
            return {"recipe_id": "safe"}
    @contextmanager
    def connection():
        yield Connection()
    repository = LiveRecipeRepository(tmp_path, connection_factory=connection)
    attack = "'; DROP TABLE recipes; --"
    repository.get_original(attack)
    assert attack not in calls[0][0] and calls[0][1] == (attack,)
    assert calls[0][0].lstrip().startswith("SELECT")


@pytest.mark.parametrize("kind", ["team_curated", "manufacturer"])
def test_independent_file_no_db(tmp_path, live_recipe, kind):
    live_recipe["source"]["kind"] = kind
    (tmp_path / "recipe.json").write_text(json.dumps(live_recipe), encoding="utf-8")
    def forbidden():
        pytest.fail("independent recipe must not require DB")
    repository = LiveRecipeRepository(tmp_path, connection_factory=forbidden)
    assert repository.get_original(live_recipe["recipe_id"]) == live_recipe
    assert curated_projection(live_recipe).source.kind == kind
    assert repository.get_curated("../../recipe") is None


def test_duplicate_file_ids_rejected(tmp_path, live_recipe):
    for name in ["a.json", "b.json"]:
        (tmp_path / name).write_text(json.dumps(live_recipe), encoding="utf-8")
    with pytest.raises(ValueError):
        read_recipe_files(tmp_path)


def test_db_config_missing_is_sanitized(monkeypatch):
    for key in ["DATABASE_URL", "DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"]:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(CatalogUnavailable):
        with read_planning_catalog():
            pytest.fail("must not connect")


def test_c0_adapter_fails_closed(request_data):
    from agent.entrypoints import to_backend_output, PlanningContractNotSupported
    from app.schemas.contracts import PlanOutput
    plan, _ = run_planning(request_data, data_mode="fixture")
    with pytest.raises(PlanningContractNotSupported):
        to_backend_output(plan)
    # Existing common schema and synthetic fixture remain unchanged.
    from app.services.fixture_agent import run_plan
    assert PlanOutput.model_validate(run_plan(request_data)).task_drafts


def test_entrypoint_invokes_graph_once(monkeypatch, request_data):
    from agent import entrypoints
    calls = []
    plan, _ = run_planning(request_data, data_mode="fixture")
    def execute(data, **kwargs):
        calls.append((data, kwargs))
        return plan, []
    monkeypatch.setattr(entrypoints, "run_planning", execute)
    with pytest.raises(entrypoints.PlanningContractNotSupported):
        entrypoints.run_plan({**request_data, "job_id": "j", "session_id": "s", "task_id": None})
    assert len(calls) == 1 and calls[0][1] == {"data_mode": "live"}


def test_individual_db_environment_is_readonly(monkeypatch):
    import sys
    from types import ModuleType
    calls = []
    driver = ModuleType("psycopg")
    rows = ModuleType("psycopg.rows")
    rows.dict_row = object()
    @contextmanager
    def connect(**kwargs):
        calls.append(kwargs)
        yield object()
    driver.connect = connect
    monkeypatch.setitem(sys.modules, "psycopg", driver)
    monkeypatch.setitem(sys.modules, "psycopg.rows", rows)
    monkeypatch.setenv("DATABASE_URL", "")
    for key in ["DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"]:
        monkeypatch.setenv(key, "synthetic-test-value")
    with read_planning_catalog():
        pass
    assert len(calls) == 1
    assert "default_transaction_read_only=on" in calls[0]["options"]
    assert calls[0]["connect_timeout"] == 3


def test_database_url_reuses_backend_reader(monkeypatch):
    import sys
    from types import ModuleType
    calls = []
    catalog = ModuleType("app.repositories.catalog")
    @contextmanager
    def reader():
        calls.append(1)
        yield object()
    catalog.read_catalog = reader
    monkeypatch.setitem(sys.modules, "app.repositories.catalog", catalog)
    monkeypatch.setenv("DATABASE_URL", "postgresql://synthetic-not-used")
    # Only import availability is needed; the existing Backend reader owns the connection.
    monkeypatch.setitem(sys.modules, "psycopg", ModuleType("psycopg"))
    rows = ModuleType("psycopg.rows")
    rows.dict_row = object()
    monkeypatch.setitem(sys.modules, "psycopg.rows", rows)
    with read_planning_catalog():
        pass
    assert calls == [1]
