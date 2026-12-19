-- =============================================================================
-- ModelBench Schema Migration (005_request_idempotency.sql)
-- Request-level Idempotency-Key table scoped by (idempotency_key, endpoint)
-- with request_hash fingerprinting to reject conflicting payload reuse.
-- =============================================================================

CREATE TABLE IF NOT EXISTS api_idempotency_keys (
    idempotency_key TEXT NOT NULL,
    endpoint        TEXT NOT NULL,
    request_hash    TEXT NOT NULL DEFAULT '',
    response_json   JSONB NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (idempotency_key, endpoint)
);

ALTER TABLE api_idempotency_keys ADD COLUMN IF NOT EXISTS request_hash TEXT NOT NULL DEFAULT '';

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        WHERE tc.table_name = 'api_idempotency_keys'
          AND tc.constraint_type = 'PRIMARY KEY'
        GROUP BY tc.constraint_name
        HAVING COUNT(*) = 1
    ) THEN
        ALTER TABLE api_idempotency_keys DROP CONSTRAINT api_idempotency_keys_pkey;
        ALTER TABLE api_idempotency_keys ADD PRIMARY KEY (idempotency_key, endpoint);
    END IF;
END $$;
