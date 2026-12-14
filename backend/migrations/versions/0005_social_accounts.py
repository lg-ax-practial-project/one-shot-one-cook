"""Map authenticated provider subjects to the existing application users."""
from alembic import op

revision = "0005_social_accounts"
down_revision = "0004_runtime_records"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE oneshot.social_accounts (
        provider text NOT NULL,
        provider_subject text NOT NULL,
        user_id text NOT NULL REFERENCES oneshot.users(user_id),
        PRIMARY KEY(provider, provider_subject),
        UNIQUE(user_id, provider)
    )""")


def downgrade():
    op.execute("LOCK TABLE oneshot.social_accounts IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().exec_driver_sql("SELECT 1 FROM oneshot.social_accounts LIMIT 1").first():
        raise RuntimeError("Export and reconcile account mappings before removing the schema.")
    op.drop_table("social_accounts", schema="oneshot")
