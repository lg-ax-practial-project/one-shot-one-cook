from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.core import config
from app.repositories.db import Failure
from agent.recognition.quality import title_order
from agent.recommendation.normalization import compact, title_targets


@contextmanager
def catalog_connection(*, read_only=True):
    if not config.DATABASE_URL:
        raise Failure(503, "CATALOG_UNAVAILABLE", "가전·레시피 DB 연결 설정을 확인해 주세요.")
    dsn = config.DATABASE_URL
    if dsn.startswith("postgresql+psycopg://"):
        dsn = "postgresql://" + dsn.removeprefix("postgresql+psycopg://")
    try:
        with psycopg.connect(dsn, connect_timeout=3, row_factory=dict_row) as conn:
            conn.read_only = read_only
            conn.execute("SET LOCAL statement_timeout = '3s'")
            yield conn
    except psycopg.Error:
        raise Failure(503, "CATALOG_UNAVAILABLE", "가전·레시피 DB를 조회할 수 없어요.") from None


def read_catalog():
    return catalog_connection()


def appliance_models(category):
    with read_catalog() as conn:
        return conn.execute(
            """SELECT model_code, display_name, appliance_type
               FROM oneshot.appliance_specs
               WHERE (%(category)s::text IS NULL OR appliance_type = %(category)s)
               ORDER BY appliance_type, display_name, model_code""",
            {"category": category},
        ).fetchall()


def appliance(model_code):
    with read_catalog() as conn:
        return conn.execute(
            """SELECT model_code, display_name, appliance_type, capabilities, source
               FROM oneshot.appliance_specs WHERE model_code = %s""",
            (model_code.strip().upper(),),
        ).fetchone()


def recipes(query):
    key = compact(query)
    targets = [compact(target) for target in title_targets(query)]
    with read_catalog() as conn:
        rows = conn.execute(
            """SELECT r.recipe_id, r.title, r.version, r.base_servings, d.name AS dish_name, r.verification, r.ingredients,
                      r.steps, r.source
               FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id = r.dish_id
               WHERE r.verification IN ('imported', 'verified')
                 AND jsonb_array_length(r.steps) > 0
                 AND (strpos(regexp_replace(lower(r.title), '[[:space:]]', '', 'g'), %(key)s) > 0
                      OR strpos(regexp_replace(lower(d.name), '[[:space:]]', '', 'g'), %(key)s) > 0
                      OR regexp_replace(lower(r.title), '[[:space:]]', '', 'g') = ANY(%(targets)s))""",
            {"key": key, "targets": targets},
        ).fetchall()
    return sorted(rows, key=lambda row: title_order(row, query))[:20]


def recommend_recipes(ingredients):
    from app.services.recommendations import legacy_catalog
    return legacy_catalog(ingredients)


def _recipes_by_id(conn, recipe_ids):
    rows = conn.execute(
        """SELECT r.recipe_id, r.dish_id, r.version, r.base_servings, r.title, d.name AS dish_name, r.verification, r.ingredients,
                  r.steps, r.source
           FROM oneshot.recipes r JOIN oneshot.dishes d ON d.dish_id = r.dish_id
           WHERE r.recipe_id = ANY(%s) AND r.verification IN ('imported', 'verified')
             AND jsonb_array_length(r.steps) > 0""",
        (recipe_ids,),
    ).fetchall()
    return {row["recipe_id"]: row for row in rows}


def recipe_by_id(recipe_id):
    with read_catalog() as conn:
        return _recipes_by_id(conn, [recipe_id]).get(recipe_id)


def recipe_replacements(recipe_ids):
    with read_catalog() as conn:
        rows = conn.execute(
            """SELECT old.recipe_id, replacement.recipe_id AS replacement_id
               FROM oneshot.recipes old
               LEFT JOIN LATERAL (
                   SELECT r.recipe_id FROM oneshot.recipes r
                   WHERE r.family_key = old.family_key AND r.version > old.version
                     AND r.verification IN ('verified', 'imported')
                     AND jsonb_array_length(r.steps) > 0
                   ORDER BY (r.verification = 'verified') DESC, r.version DESC LIMIT 1
               ) replacement ON true
               WHERE old.recipe_id = ANY(%s) AND old.verification = 'retired'""",
            (recipe_ids,),
        ).fetchall()
    return {row["recipe_id"]: row["replacement_id"] for row in rows}


# Tune against labeled examples before expanding the pilot catalog.
PILOT_MAX_COSINE_DISTANCE = 0.50


def similar(kind, model, vector):
    with read_catalog() as conn:
        extension = conn.execute(
            """SELECT n.nspname FROM pg_extension e
               JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'vector'"""
        ).fetchone()
        if extension is None:
            raise Failure(503, "CATALOG_UNAVAILABLE", "벡터 검색 저장소를 확인해 주세요.")
        schema = extension["nspname"]
        statement = sql.SQL(
            """SELECT entity_id, label FROM oneshot.catalog_embedding_pilot
               WHERE entity_type = %(kind)s AND model = %(model)s
                 AND (%(kind)s <> 'dish' OR EXISTS (
                     SELECT 1 FROM oneshot.recipes r
                     WHERE r.dish_id = catalog_embedding_pilot.entity_id
                       AND r.verification IN ('imported', 'verified')
                       AND jsonb_array_length(r.steps) > 0
                 ))
                 AND embedding OPERATOR({op}.<=>) %(vector)s::{vector_type} <= %(max_distance)s
               ORDER BY embedding OPERATOR({op}.<=>) %(vector)s::{vector_type}, entity_id LIMIT 3"""
        ).format(op=sql.Identifier(schema), vector_type=sql.Identifier(schema, "vector"))
        return conn.execute(
            statement,
            {"kind": kind, "model": model, "vector": vector,
             "max_distance": PILOT_MAX_COSINE_DISTANCE},
        ).fetchall()
