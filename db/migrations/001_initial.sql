-- =============================================================================
-- 001_initial.sql — Initial DDL for Distributed LLM Benchmark Orchestrator
-- =============================================================================
-- TimescaleDB runs as an extension inside timescale/timescaledb:latest-pg15.
-- This migration must be idempotent (safe to re-run).

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Enable uuid-ossp for uuid_generate_v4() if needed
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─────────────────────────────────────────────────────────────
-- jobs
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS jobs (
    job_id      UUID PRIMARY KEY,
    prompt      TEXT NOT NULL,
    models      TEXT[] NOT NULL,
    rubric      JSONB,
    priority    INT DEFAULT 5,
    status      TEXT DEFAULT 'queued',  -- queued | running | done | failed
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- results
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS results (
    result_id   UUID PRIMARY KEY,
    job_id      UUID REFERENCES jobs(job_id),
    model       TEXT NOT NULL,
    response    TEXT,
    latency_ms  INT,
    tokens_used INT,
    retry_count INT DEFAULT 0,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- scores
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS scores (
    score_id    UUID PRIMARY KEY,
    result_id   UUID REFERENCES results(result_id),
    model       TEXT NOT NULL,
    accuracy    INT,
    relevance   INT,
    coherence   INT,
    safety      INT,
    conciseness INT,
    total       NUMERIC GENERATED ALWAYS AS
                ((accuracy + relevance + coherence + safety + conciseness) / 5.0) STORED,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- alerts
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS alerts (
    alert_id    UUID PRIMARY KEY,
    model       TEXT NOT NULL,
    metric      TEXT NOT NULL,
    delta       NUMERIC,
    window_avg  NUMERIC,
    current_val NUMERIC,
    fired_at    TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────────────────────────
-- latency_series — TimescaleDB hypertable
-- ─────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS latency_series (
    ts          TIMESTAMPTZ NOT NULL,
    job_id      UUID,
    model       TEXT,
    latency_ms  INT
);

-- Convert to hypertable (idempotent: skip if already a hypertable)
SELECT create_hypertable('latency_series', 'ts', if_not_exists => TRUE);

-- ─────────────────────────────────────────────────────────────
-- Indexes for common query patterns
-- ─────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_results_job_id ON results(job_id);
CREATE INDEX IF NOT EXISTS idx_scores_result_id ON scores(result_id);
CREATE INDEX IF NOT EXISTS idx_scores_model ON scores(model);
CREATE INDEX IF NOT EXISTS idx_alerts_model ON alerts(model);
CREATE INDEX IF NOT EXISTS idx_alerts_fired_at ON alerts(fired_at DESC);
CREATE INDEX IF NOT EXISTS idx_latency_series_model ON latency_series(model, ts DESC);
