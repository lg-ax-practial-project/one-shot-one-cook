"""Read-only catalog boundary. Live connection failures never fall back to fixtures."""
from contextlib import contextmanager
from copy import deepcopy
import json
import logging
import os
from pathlib import Path
from typing import Protocol

from .schemas import CuratedRecipe

RECIPE_DIR = Path(__file__).resolve().parents[1] / "recipes"
FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "recipes"


class CatalogUnavailable(RuntimeError):
    pass


def _catalog_failure(stage, error, driver=None):
    # Fixed fields only: never log repr(error), a DSN, SQL parameters, environment
    # values or exc_info (driver errors can contain credentials/server details).
    logging.getLogger(__name__).warning(
        'catalog_unavailable stage=%s exception=%s exception_module=%s sqlstate=%s driver_impl=%s',
        stage, type(error).__name__, type(error).__module__, getattr(error, 'sqlstate', None),
        getattr(getattr(driver, 'pq', None), '__impl__', None))


class RecipeRepository(Protocol):
    data_mode: str
    def get_original(self, recipe_id: str) -> dict | None: ...
    def get_curated(self, recipe_id: str) -> dict | None: ...


def curated_projection(raw: dict) -> CuratedRecipe:
    keys = CuratedRecipe.model_fields
    return CuratedRecipe.model_validate({k: v for k, v in raw.items() if k in keys})


def read_recipe_files(directory: Path) -> dict[str, dict]:
    # Never construct filesystem paths from untrusted recipe IDs.
    result = {}
    for path in sorted(directory.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        rid = raw["recipe_id"]
        if rid in result:
            raise ValueError("duplicate curated recipe ID")
        result[rid] = raw
    return result


@contextmanager
def read_planning_catalog():
    # Reuse Backend's configured read-only connection whenever available. Import
    # lazily so offline algorithms do not require app runtime tokens or psycopg.
    stage, driver = 'driver_import', None
    try:
        import psycopg
        driver = psycopg
        from psycopg.rows import dict_row
        stage = 'configuration'
        if os.getenv("DATABASE_URL", "").strip():
            from app.repositories.catalog import read_catalog
            stage = 'connect'
            with read_catalog() as conn:
                stage = 'query'
                yield conn
        else:
            from app.core.db_settings import sslmode as db_sslmode
            required = ["DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"]
            if not all(os.getenv(key) for key in required):
                raise CatalogUnavailable("Catalog connection is not configured")
            stage = 'connect'
            with psycopg.connect(host=os.environ["DB_HOST"], port=os.getenv("DB_PORT", "5432"),
                                  dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                                  password=os.environ["DB_PASSWORD"], connect_timeout=3, sslmode=db_sslmode(),
                                  options="-c default_transaction_read_only=on -c statement_timeout=3000",
                                  row_factory=dict_row) as conn:
                stage = 'query'
                yield conn
    except CatalogUnavailable as exc:
        _catalog_failure(stage, exc, driver)
        raise
    except Exception as exc:
        database_error = driver is not None and isinstance(exc, driver.Error)
        if not (database_error or isinstance(exc, (ImportError, OSError)) or getattr(exc, 'code', None) == 'CATALOG_UNAVAILABLE'):
            # A caller's semantic validation failure is not a DB outage (e.g.
            # EMBEDDING_INCOMPATIBLE from metadata inside the context manager).
            raise
        _catalog_failure(stage, exc, driver)
        # No DSN, driver exception, environment values or credentials escape here.
        raise CatalogUnavailable("Read-only catalog query failed") from None


class LiveRecipeRepository:
    data_mode = "live"

    def __init__(self, directory: Path = RECIPE_DIR, connection_factory=read_planning_catalog):
        self.curated = read_recipe_files(directory)
        self.connection_factory = connection_factory

    def get_curated(self, recipe_id):
        return deepcopy(self.curated.get(recipe_id))

    def list_recipes(self, query=""):
        with self.connection_factory() as conn:
            # v3 TASK 11.1: only selectable (non-retired) versions are offered; retired rows stay for history lookups.
            return conn.execute("""SELECT recipe_id, title, version, base_servings FROM oneshot.recipes
                                   WHERE title ILIKE %s AND verification <> 'retired'
                                   ORDER BY recipe_id LIMIT 20""", (f"%{query}%",)).fetchall()

    def get_original(self, recipe_id):
        independent = self.curated.get(recipe_id)
        if independent and independent.get("source", {}).get("kind") in {"team_curated", "manufacturer"}:
            return deepcopy(independent)
        with self.connection_factory() as conn:
            return conn.execute(
                """SELECT recipe_id, dish_id, version, title, base_servings, ingredients,
                          steps, adjust_rules, source, verification
                   FROM oneshot.recipes WHERE recipe_id = %s""", (recipe_id,)
            ).fetchone()

    def active_replacement(self, recipe_id):
        """Read-only: the newest usable version of a retired recipe's family (same rule as the Backend catalog)."""
        with self.connection_factory() as conn:
            row = conn.execute(
                """SELECT r.recipe_id FROM oneshot.recipes old
                   JOIN oneshot.recipes r ON r.family_key = old.family_key AND r.version > old.version
                   WHERE old.recipe_id = %s AND old.verification = 'retired'
                     AND r.verification IN ('verified', 'imported') AND jsonb_array_length(r.steps) > 0
                   ORDER BY (r.verification = 'verified') DESC, r.version DESC LIMIT 1""", (recipe_id,)
            ).fetchone()
        return row["recipe_id"] if row else None

    def find_demo_recipes(self):
        with self.connection_factory() as conn:
            return conn.execute(
                """SELECT recipe_id, title, version, base_servings, source, verification
                   FROM oneshot.recipes
                   WHERE title ILIKE %s OR title ILIKE %s OR title ILIKE %s
                   ORDER BY recipe_id""", ("%카레%", "%가라아게%", "%카라아게%")
            ).fetchall()


class FixtureRecipeRepository:
    data_mode = "fixture"

    def __init__(self, directory: Path = FIXTURE_DIR):
        self.curated = read_recipe_files(directory)

    def get_curated(self, recipe_id):
        return deepcopy(self.curated.get(recipe_id))

    def get_original(self, recipe_id):
        return self.get_curated(recipe_id)


class ApplianceRepository:
    """Catalog choices and account-owned registrations have distinct interfaces."""
    def __init__(self, connection_factory=read_planning_catalog):
        self.connection_factory = connection_factory

    def list_models(self, query=""):
        with self.connection_factory() as conn:
            return conn.execute(
                """SELECT model_code, display_name, appliance_type, capabilities, source,
                          verified_on, thinq_api_status FROM oneshot.appliance_specs
                   WHERE model_code ILIKE %s OR display_name ILIKE %s
                   ORDER BY model_code LIMIT 500""", (f"%{query}%", f"%{query}%")
            ).fetchall()


    def get_model(self, model_code):
        with self.connection_factory() as conn:
            return conn.execute(
                """SELECT model_code, display_name, appliance_type, capabilities, source,
                          verified_on, thinq_api_status FROM oneshot.appliance_specs WHERE model_code = %s""",
                (model_code.strip().upper(),)
            ).fetchone()

    def get_registered(self, owner_id, appliance_ids):
        if not owner_id:
            raise ValueError("verified owner context is required")
        with self.connection_factory() as conn:
            return conn.execute(
                """SELECT s.model_code, s.display_name, s.appliance_type, s.capabilities, s.source,
                          s.verified_on, s.thinq_api_status, u.appliance_id
                   FROM oneshot.user_appliances u JOIN oneshot.appliance_specs s USING (model_code)
                   WHERE u.user_id = %s AND u.appliance_id = ANY(%s) AND u.removed_at IS NULL
                   ORDER BY u.appliance_id""", (owner_id, appliance_ids)
            ).fetchall()


class InlineRecipeRepository:
    """Developer text only, not a DB registration or Menu Recognition result."""
    data_mode = "live"

    def __init__(self, original):
        self.original = deepcopy(original)

    def get_original(self, recipe_id):
        return deepcopy(self.original) if recipe_id == self.original["recipe_id"] else None

    def get_curated(self, recipe_id):
        return None
