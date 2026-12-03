"""Add D4 dishes, recipe versions and menu input records."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_d4_catalog"
down_revision = "0001_d4_foundation"
branch_labels = None
depends_on = None

SCHEMA = "oneshot"
TIMESTAMP = sa.DateTime(timezone=True)


def created_at():
    return sa.Column("created_at", TIMESTAMP, nullable=False, server_default=sa.func.now())


def updated_at():
    return sa.Column("updated_at", TIMESTAMP, nullable=False, server_default=sa.func.now())


def upgrade():
    op.create_table(
        "dishes",
        sa.Column("dish_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("normalized_name", sa.Text(), nullable=False),
        sa.Column("aliases", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("category", sa.Text()),
        sa.Column("embedding_text", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.Text()),
        sa.Column("embedded_at", TIMESTAMP),
        created_at(),
        updated_at(),
        schema=SCHEMA,
    )
    op.create_index("ix_dishes_normalized_name", "dishes", ["normalized_name"], schema=SCHEMA)
    op.create_table(
        "recipes",
        sa.Column("recipe_id", sa.Text(), primary_key=True),
        sa.Column("dish_id", sa.Text(), sa.ForeignKey("oneshot.dishes.dish_id"), nullable=False),
        sa.Column("family_key", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("base_servings", sa.Integer()),
        sa.Column("ingredients", JSONB, nullable=False),
        sa.Column("steps", JSONB, nullable=False),
        sa.Column("adjust_rules", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("verification", sa.Text(), nullable=False),
        sa.Column("source", JSONB, nullable=False),
        sa.Column("language", sa.Text()),
        sa.Column("extra_metadata", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("content_hash", sa.Text()),
        sa.Column("checked_on", sa.Date()),
        created_at(),
        sa.UniqueConstraint("family_key", "version", name="uq_recipes_family_version"),
        sa.CheckConstraint("base_servings IS NULL OR base_servings >= 1", name="ck_recipe_servings"),
        sa.CheckConstraint("version >= 1", name="ck_recipe_version"),
        sa.CheckConstraint(
            "verification IN ('imported', 'verified', 'fixture', 'retired')", name="ck_recipe_verification"
        ),
        sa.CheckConstraint(
            "verification <> 'verified' OR (base_servings IS NOT NULL "
            "AND jsonb_typeof(source) = 'object' AND source <> '{}'::jsonb)",
            name="ck_verified_recipe_source",
        ),
        schema=SCHEMA,
    )
    op.create_index("ix_recipes_title", "recipes", ["title"], schema=SCHEMA)
    op.create_index("ix_recipes_dish_verification", "recipes", ["dish_id", "verification"], schema=SCHEMA)
    op.create_table(
        "menu_requests",
        sa.Column("request_id", sa.Text(), primary_key=True),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("oneshot.users.user_id"), nullable=False),
        sa.Column("input_type", sa.Text(), nullable=False),
        sa.Column("input_text", sa.Text()),
        sa.Column("link_url", sa.Text()),
        sa.Column("candidates", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("matched_dish_id", sa.Text(), sa.ForeignKey("oneshot.dishes.dish_id")),
        sa.Column("matched_recipe_id", sa.Text(), sa.ForeignKey("oneshot.recipes.recipe_id")),
        sa.Column("status", sa.Text(), nullable=False, server_default="pending"),
        created_at(),
        updated_at(),
        sa.CheckConstraint("status <> 'identified' OR matched_dish_id IS NOT NULL", name="ck_identified_dish"),
        schema=SCHEMA,
    )
    op.create_index("ix_menu_requests_user_created", "menu_requests", ["user_id", "created_at"], schema=SCHEMA)


def downgrade():
    raise RuntimeError("This migration is forward-only to preserve application records.")
