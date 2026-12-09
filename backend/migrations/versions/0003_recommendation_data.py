"""Versioned ingredient roles and measured menu popularity. CP-1 approval required."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = '0003_recommendation_data'
down_revision = '0002_d4_catalog'
branch_labels = depends_on = None


def upgrade():
    op.create_unique_constraint('uq_recipe_id_version', 'recipes', ['recipe_id', 'version'], schema='oneshot')
    op.create_table(
        'recipe_ingredient_roles',
        sa.Column('recipe_id', sa.Text(), primary_key=True),
        sa.Column('recipe_version', sa.Integer(), primary_key=True),
        sa.Column('ingredient_key', sa.Text(), primary_key=True),
        sa.Column('role', sa.Text(), nullable=False, server_default='UNKNOWN'),
        sa.Column('is_required', sa.Boolean()),
        sa.Column('role_source', sa.Text()),
        sa.Column('role_verified', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('label_version', sa.Text(), nullable=False),
        sa.Column('recipe_content_hash', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['recipe_id', 'recipe_version'], ['oneshot.recipes.recipe_id', 'oneshot.recipes.version']),
        sa.CheckConstraint("role IN ('MAIN','SUB','SEASONING','UNKNOWN')", name='ck_role_enum'),
        sa.CheckConstraint("role_source IS NULL OR role_source IN ('LLM','MANUAL','SOURCE')", name='ck_role_source'),
        sa.CheckConstraint("NOT role_verified OR role_source IS NOT DISTINCT FROM 'MANUAL'", name='ck_role_verified_manual'),
        sa.CheckConstraint("recipe_content_hash ~ '^[0-9a-f]{64}$'", name='ck_role_content_hash'),
        sa.CheckConstraint("length(ingredient_key)>0 AND length(label_version)>0", name='ck_role_keys'),
        schema='oneshot',
    )
    op.execute("""CREATE FUNCTION oneshot.check_role_ingredient_key() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM oneshot.recipes r,
                         LATERAL jsonb_array_elements(r.ingredients) i
                         WHERE r.recipe_id=NEW.recipe_id AND r.version=NEW.recipe_version
                           AND i->>'key'=NEW.ingredient_key) THEN
            RAISE EXCEPTION 'ingredient key not in recipe' USING ERRCODE='23503';
          END IF;
          RETURN NEW;
        END $$""")
    op.execute("""CREATE TRIGGER role_ingredient_key BEFORE INSERT OR UPDATE ON oneshot.recipe_ingredient_roles
                  FOR EACH ROW EXECUTE FUNCTION oneshot.check_role_ingredient_key()""")
    op.create_table(
        'menu_popularity',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('menu_id', sa.Text(), sa.ForeignKey('oneshot.dishes.dish_id'), nullable=False),
        sa.Column('source', sa.Text(), nullable=False),
        sa.Column('search_terms', JSONB, nullable=False),
        sa.Column('region', sa.Text(), nullable=False),
        sa.Column('period_start', sa.Date(), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('raw_ratio', sa.Numeric()),
        sa.Column('anchor_keyword', sa.Text()),
        sa.Column('raw_data', JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column('score', sa.Numeric()),
        sa.Column('status', sa.Text(), nullable=False),
        sa.Column('normalization_version', sa.Text(), nullable=False),
        sa.Column('collected_at', sa.DateTime(timezone=True)),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('menu_id','source','region','period_start','period_end','normalization_version', name='uq_popularity_cohort_menu'),
        sa.CheckConstraint("score IS NULL OR score BETWEEN 0 AND 100", name='ck_popularity_score'),
        sa.CheckConstraint("raw_ratio IS NULL OR raw_ratio >= 0", name='ck_popularity_raw_ratio'),
        sa.CheckConstraint("period_start<=period_end", name='ck_popularity_period'),
        sa.CheckConstraint("status IN ('MEASURED','UNMEASURED','INSUFFICIENT_DATA','FAILED','STALE')", name='ck_popularity_status'),
        sa.CheckConstraint("jsonb_typeof(search_terms)='array' AND jsonb_array_length(search_terms)>0", name='ck_popularity_terms'),
        sa.CheckConstraint("jsonb_typeof(raw_data)='object'", name='ck_popularity_raw_object'),
        sa.CheckConstraint("status<>'MEASURED' OR (score IS NOT NULL AND raw_ratio IS NOT NULL AND collected_at IS NOT NULL AND anchor_keyword IS NOT NULL AND length(anchor_keyword)>0 AND raw_data<>'{}'::jsonb)", name='ck_popularity_measured'),
        sa.CheckConstraint("status='MEASURED' OR score IS NULL", name='ck_popularity_unmeasured_null'),
        schema='oneshot',
    )


def downgrade():
    op.drop_table('menu_popularity', schema='oneshot')
    op.drop_table('recipe_ingredient_roles', schema='oneshot')
    op.execute('DROP FUNCTION oneshot.check_role_ingredient_key()')
    op.drop_constraint('uq_recipe_id_version', 'recipes', schema='oneshot', type_='unique')
