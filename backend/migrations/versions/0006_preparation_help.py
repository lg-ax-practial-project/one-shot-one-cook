"""Create or validate the preparation-help table already created by an editor."""
import sqlalchemy as sa
from alembic import op

revision = "0006_preparation_help"
down_revision = "0005_social_accounts"
branch_labels = depends_on = None

# No source content is seeded here. Existing RDS draft rows must be preserved.
EXPECTED = {
    "help_id": "text", "version": "integer", "category": "text", "title": "text",
    "aliases": "jsonb", "description": "text", "steps": "jsonb", "tips": "jsonb",
    "image_refs": "jsonb", "source": "jsonb", "status": "text",
    "created_at": "timestamp with time zone", "updated_at": "timestamp with time zone",
}
DEFAULTS = {"version": "1", "aliases": "'[]'::jsonb", "steps": "'[]'::jsonb",
            "tips": "'[]'::jsonb", "image_refs": "'[]'::jsonb", "status": "'draft'::text",
            "created_at": "now()", "updated_at": "now()"}


def validate_table(connection):
    columns = connection.execute(sa.text("""
        SELECT a.attname AS name, format_type(a.atttypid, a.atttypmod) AS type,
               a.attnotnull AS required, pg_get_expr(d.adbin, d.adrelid) AS default_value
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
        WHERE n.nspname = 'oneshot' AND c.relname = 'preparation_help'
          AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
    """)).mappings().all()
    actual = {row["name"]: row for row in columns}
    if set(actual) != set(EXPECTED):
        raise RuntimeError("preparation_help column names differ; reconcile the table before migration")
    for name, dtype in EXPECTED.items():
        row = actual[name]
        if row["type"] != dtype or not row["required"] or row["default_value"] != DEFAULTS.get(name):
            raise RuntimeError("preparation_help column definition differs: " + name)
    primary = sa.inspect(connection).get_pk_constraint("preparation_help", schema="oneshot")
    if primary.get("constrained_columns") != ["help_id", "version"]:
        raise RuntimeError("preparation_help needs primary key (help_id, version)")


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS oneshot.preparation_help (
        help_id text NOT NULL,
        version integer NOT NULL DEFAULT 1,
        category text NOT NULL,
        title text NOT NULL,
        aliases jsonb NOT NULL DEFAULT '[]'::jsonb,
        description text NOT NULL,
        steps jsonb NOT NULL DEFAULT '[]'::jsonb,
        tips jsonb NOT NULL DEFAULT '[]'::jsonb,
        image_refs jsonb NOT NULL DEFAULT '[]'::jsonb,
        source jsonb NOT NULL,
        status text NOT NULL DEFAULT 'draft',
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT preparation_help_pkey PRIMARY KEY (help_id, version)
    )""")
    validate_table(op.get_bind())


def downgrade():
    raise RuntimeError("This migration is forward-only to preserve preparation-help content.")
