"""Create the D4 users, appliance catalog, user appliances and request keys."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_d4_foundation"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "oneshot"
TIMESTAMP = sa.DateTime(timezone=True)


def timestamp(name, *, required=False):
    return sa.Column(
        name, TIMESTAMP, nullable=not required,
        server_default=sa.func.now() if required else None,
    )


def upgrade():
    op.execute(sa.schema.CreateSchema(SCHEMA, if_not_exists=True))
    op.create_table(
        "users",
        sa.Column("user_id", sa.Text(), primary_key=True),
        sa.Column("display_name", sa.Text()),
        sa.Column("default_preferences", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("consent_version", sa.Text()),
        timestamp("consented_at"),
        timestamp("created_at", required=True),
        timestamp("updated_at", required=True),
        schema=SCHEMA,
    )
    op.create_table(
        "appliance_specs",
        sa.Column("model_code", sa.Text(), primary_key=True),
        sa.Column("brand", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("appliance_type", sa.Text(), nullable=False),
        sa.Column("capabilities", JSONB, nullable=False),
        sa.Column("source", JSONB, nullable=False),
        sa.Column("verified_on", sa.Date()),
        sa.Column("thinq_api_status", sa.Text(), nullable=False, server_default="unverified"),
        timestamp("created_at", required=True),
        timestamp("updated_at", required=True),
        schema=SCHEMA,
    )
    op.create_table(
        "user_appliances",
        sa.Column("appliance_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("oneshot.users.user_id"), nullable=False),
        sa.Column("model_code", sa.Text(), sa.ForeignKey("oneshot.appliance_specs.model_code"), nullable=False),
        sa.Column("nickname", sa.Text()),
        sa.Column("registered_via", sa.Text(), nullable=False),
        sa.Column("thinq_device_id", sa.Text()),
        sa.Column("connection", sa.Text(), nullable=False, server_default="not_connected"),
        timestamp("registered_at", required=True),
        timestamp("removed_at"),
        sa.UniqueConstraint("user_id", "thinq_device_id", name="uq_user_appliances_thinq"),
        schema=SCHEMA,
    )
    op.create_index("ix_user_appliances_owner_removed", "user_appliances", ["user_id", "removed_at"], schema=SCHEMA)
    op.create_table(
        "request_keys",
        sa.Column("user_id", sa.Text(), sa.ForeignKey("oneshot.users.user_id"), primary_key=True),
        sa.Column("route", sa.Text(), primary_key=True),
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("input_digest", sa.Text(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=False),
        sa.Column("response", JSONB, nullable=False),
        sa.Column("expires_at", TIMESTAMP, nullable=False),
        timestamp("created_at", required=True),
        schema=SCHEMA,
    )
    op.create_index("ix_request_keys_expires_at", "request_keys", ["expires_at"], schema=SCHEMA)


def downgrade():
    raise RuntimeError("This migration is forward-only to preserve application records.")
