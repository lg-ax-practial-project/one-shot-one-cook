"""Read-only catalog boundary. Live connection failures never fall back to fixtures."""
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
from typing import Protocol

from .schemas import CuratedRecipe

RECIPE_DIR = Path(__file__).resolve().parents[1] / "recipes"
FIXTURE_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "recipes"


class CatalogUnavailable(RuntimeError):
    pass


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
    try:
        import psycopg
        from psycopg.rows import dict_row
        if os.getenv("DATABASE_URL", "").strip():
            from app.repositories.catalog import read_catalog
            with read_catalog() as conn:
                yield conn
        else:
            required = ["DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD"]
            if not all(os.getenv(key) for key in required):
                raise CatalogUnavailable("Catalog connection is not configured")
            with psycopg.connect(host=os.environ["DB_HOST"], port=os.getenv("DB_PORT", "5432"),
                                  dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                                  password=os.environ["DB_PASSWORD"], connect_timeout=3,
                                  options="-c default_transaction_read_only=on -c statement_timeout=3000",
                                  row_factory=dict_row) as conn:
                yield conn
    except CatalogUnavailable:
        raise
    except Exception:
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
            return conn.execute("""SELECT recipe_id, title, version, base_servings FROM oneshot.recipes
                                   WHERE title ILIKE %s ORDER BY recipe_id LIMIT 20""", (f"%{query}%",)).fetchall()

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
