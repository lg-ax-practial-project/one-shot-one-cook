-- Run explicitly after the D4 migrations on the intended development database.
-- pgvector must already be installed.
DO $pilot$
DECLARE
    vector_schema name;
BEGIN
    SELECT n.nspname INTO STRICT vector_schema
    FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
    WHERE e.extname = 'vector';

    EXECUTE format(
        'CREATE TABLE IF NOT EXISTS oneshot.catalog_embedding_pilot (
            entity_type text NOT NULL CHECK (entity_type IN (''dish'', ''appliance'')),
            entity_id text NOT NULL,
            label text NOT NULL,
            embedding_text text NOT NULL,
            model text NOT NULL,
            embedding %I.vector(1536) NOT NULL,
            embedded_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (entity_type, entity_id, model)
        )', vector_schema
    );
END
$pilot$;
