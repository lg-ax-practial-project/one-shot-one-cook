from contextlib import nullcontext

import psycopg

from app.repositories.catalog import catalog_connection, read_catalog
from app.repositories.db import demand, uid


def list_for(owner):
    with read_catalog() as conn:
        return conn.execute(
            """SELECT u.appliance_id, u.model_code, s.display_name, s.appliance_type, u.connection,
                      (u.registered_via = 'mock') AS is_demo
               FROM oneshot.user_appliances u JOIN oneshot.appliance_specs s USING (model_code)
               WHERE u.user_id = %s AND u.removed_at IS NULL
               ORDER BY u.registered_at, u.appliance_id""",
            (owner,),
        ).fetchall()


def register(owner, model_code, *, db=None):
    # In PostgreSQL mode register the appliance and the request receipt atomically.
    connection = nullcontext(db) if isinstance(db, psycopg.Connection) else catalog_connection(read_only=False)
    with connection as conn:
        model = conn.execute(
            """SELECT model_code, display_name, appliance_type
               FROM oneshot.appliance_specs WHERE model_code = %s""",
            (model_code,),
        ).fetchone()
        demand(model is not None, "UNSUPPORTED_MODEL", "가전 목록에서 지원 모델을 선택해 주세요.", 422)
        conn.execute("INSERT INTO oneshot.users (user_id) VALUES (%s) ON CONFLICT DO NOTHING", (owner,))
        # Serialize registration for the same user, including requests with different keys.
        conn.execute("SELECT user_id FROM oneshot.users WHERE user_id = %s FOR UPDATE", (owner,))
        existing = conn.execute(
            """SELECT appliance_id, connection, (registered_via = 'mock') AS is_demo FROM oneshot.user_appliances
               WHERE user_id = %s AND model_code = %s AND removed_at IS NULL
               ORDER BY registered_at, appliance_id LIMIT 1""",
            (owner, model_code),
        ).fetchone()
        if existing:
            return 200, {**model, **existing}
        registered = conn.execute(
            """INSERT INTO oneshot.user_appliances (appliance_id, user_id, model_code, registered_via)
               VALUES (%s, %s, %s, 'manual') RETURNING appliance_id, connection, false AS is_demo""",
            (uid("app"), owner, model_code),
        ).fetchone()
        return 201, {**model, **registered}
