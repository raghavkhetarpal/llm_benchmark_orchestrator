-- =============================================================================
-- ModelBench Schema Migration (004_outbox.sql)
-- Transactional outbox for durable Postgres -> Redis Streams handoff.
-- Eliminates orphaned queued DB rows and unsafe compensating deletes on
-- ambiguous enqueue timeouts.
-- =============================================================================

CREATE TABLE IF NOT EXISTS job_outbox (
    outbox_id      UUID PRIMARY KEY,
    job_id         UUID NOT NULL REFERENCES jobs(job_id) ON DELETE CASCADE,
    payload        JSONB NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending', -- pending | dispatched
    attempts       INT NOT NULL DEFAULT 0,
    last_error     TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    dispatched_at  TIMESTAMPTZ,
    UNIQUE (job_id)
);

CREATE INDEX IF NOT EXISTS idx_job_outbox_pending ON job_outbox(status, created_at);
