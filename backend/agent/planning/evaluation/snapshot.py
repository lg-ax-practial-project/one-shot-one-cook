"""Frozen recipe snapshots for reproducible Planning evaluation.

Export reads the shared catalog through a READ ONLY transaction only. Evaluation runs never
touch the catalog: they read the frozen JSON snapshots through SnapshotRepository.
"""
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
import hashlib
import json
import random
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"
RECIPE_DIR = DATA_DIR / "recipes"
FIELDS = ["recipe_id", "dish_id", "version", "title", "base_servings", "ingredients", "steps",
          "adjust_rules", "source", "verification"]


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def content_hash(recipe):
    return hashlib.sha256(json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def safe_name(recipe_id):
    if not recipe_id or any(not (c.isalnum() or c in "-_.") for c in recipe_id) or recipe_id.startswith("."):
        raise ValueError("unsafe recipe id")
    return recipe_id + ".json"


class SnapshotRepository:
    """Live-mode repository over frozen snapshots (no curated data, no DB)."""
    data_mode = "live"

    def __init__(self, directory=RECIPE_DIR, extra=None):
        self.recipes = {}
        for path in sorted(Path(directory).glob("*.json")):
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.recipes[raw["recipe"]["recipe_id"]] = raw["recipe"]
        self.recipes.update(deepcopy(extra or {}))

    def get_original(self, recipe_id):
        return deepcopy(self.recipes.get(recipe_id))

    def get_curated(self, recipe_id):
        return None


def read_only_connection():
    """Shared catalog connection that cannot write: session default + explicit READ ONLY transaction."""
    import os
    import psycopg
    from psycopg.rows import dict_row
    dsn = os.environ["DATABASE_URL"]
    if dsn.startswith("postgresql+psycopg://"):
        dsn = "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
    conn = psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row,
                           options="-c default_transaction_read_only=on -c statement_timeout=15000")
    conn.read_only = True
    return conn


def export(recipe_ids, directory=RECIPE_DIR, connection=None):
    """Freeze recipes. Returns {recipe_id: content_hash}; missing IDs map to None."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    conn = connection or read_only_connection()
    result = {}
    try:
        with conn.transaction(force_rollback=True):
            assert conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
            for rid in recipe_ids:
                row = conn.execute(f"SELECT {', '.join(FIELDS)} FROM oneshot.recipes WHERE recipe_id = %s",
                                   (rid,)).fetchone()
                if row is None:
                    result[rid] = None
                    continue
                recipe = _plain(dict(row))
                digest = content_hash(recipe)
                (directory / safe_name(rid)).write_text(json.dumps(
                    {"snapshot_schema": "planning-recipe-snapshot/v1", "exported_on": date.today().isoformat(),
                     "source": "shared catalog oneshot.recipes (READ ONLY)", "content_sha256": digest,
                     "recipe": recipe}, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
                result[rid] = digest
    finally:
        if connection is None:
            conn.close()
    return result


def strata(recipe):
    """Stratum used only for held-out sampling (current code rules, not a safety verdict)."""
    from ..autogen import HEAT, risk_rule
    text = " ".join(s.get("instruction", "") for s in recipe.get("steps") or [])
    if any(w in text for w in ["오븐", "전자레인지", "에어프라이"]):
        return "oven_microwave"
    heat = bool(HEAT.search(text))
    if not heat:
        return "no_heat"
    return "risk_heat" if risk_rule(recipe) else "plain_heat"


def sample_heldout(seed, exclude, quota, connection=None):
    """Stratified random sample, decided before any development uses it."""
    conn = connection or read_only_connection()
    try:
        with conn.transaction(force_rollback=True):
            rows = conn.execute("SELECT recipe_id, title, ingredients, steps FROM oneshot.recipes "
                                "ORDER BY recipe_id").fetchall()
    finally:
        if connection is None:
            conn.close()
    pools = {}
    for row in rows:
        if row["recipe_id"] in exclude or not row.get("steps") or not row.get("ingredients"):
            continue
        pools.setdefault(strata(dict(row)), []).append(row["recipe_id"])
    rng = random.Random(seed)
    picked = {}
    for name, count in quota.items():
        pool = sorted(pools.get(name, []))
        picked[name] = rng.sample(pool, min(count, len(pool)))
    return picked, {k: len(v) for k, v in pools.items()}
