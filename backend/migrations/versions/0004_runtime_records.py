"""Store runtime state beside the catalog. Activation is a separate cutover."""

from alembic import op

revision = "0004_runtime_records"
down_revision = "0003_recommendation_data"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE oneshot.records (
            kind text NOT NULL,
            owner text NOT NULL REFERENCES oneshot.users(user_id),
            id text NOT NULL,
            data jsonb NOT NULL,
            PRIMARY KEY (kind, owner, id)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_records_active_session ON oneshot.records(owner)
        WHERE kind = 'session' AND data ->> 'state' IN ('planning','ready','cooking','plan_failed')
    """)
    op.execute("""
        CREATE INDEX ix_records_saved ON oneshot.records(owner, (data ->> 'saved_at') DESC, id)
        WHERE kind = 'session' AND data ->> 'state' = 'saved'
    """)
    op.execute("""
        CREATE INDEX ix_records_job_status ON oneshot.records ((data ->> 'status'))
        WHERE kind = 'job'
    """)
    op.execute("""
        CREATE TABLE oneshot.outbox (
            job text PRIMARY KEY,
            owner text NOT NULL REFERENCES oneshot.users(user_id),
            kind text NOT NULL,
            attempt integer NOT NULL,
            rowid bigint GENERATED ALWAYS AS IDENTITY UNIQUE
        )
    """)
    op.execute("""
        CREATE TABLE oneshot.guest_tokens (
            digest text PRIMARY KEY,
            owner text NOT NULL REFERENCES oneshot.users(user_id),
            issued bigint NOT NULL,
            expires bigint NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE oneshot.receipts (
            owner text NOT NULL REFERENCES oneshot.users(user_id),
            scope text NOT NULL,
            key text NOT NULL,
            digest text NOT NULL,
            code integer NOT NULL,
            body text NOT NULL,
            created double precision NOT NULL,
            PRIMARY KEY (owner, scope, key)
        )
    """)


def downgrade():
    # Refuse a destructive downgrade after accepting live writes.
    for table in ("outbox", "receipts", "guest_tokens", "records"):
        op.execute(f"LOCK TABLE oneshot.{table} IN ACCESS EXCLUSIVE MODE")
        if op.get_bind().exec_driver_sql(f"SELECT 1 FROM oneshot.{table} LIMIT 1").first():
            raise RuntimeError("Export and reconcile runtime data before removing the schema.")
    for table in ("outbox", "receipts", "guest_tokens", "records"):
        op.drop_table(table, schema="oneshot")
