-- =============================================================================
-- ModelBench Schema Migration (002_modelbench.sql)
-- Idempotent upgrade: experiments, structured errors, judge rationales,
-- category-aware regression alerts, and DB-level idempotency constraints.
-- =============================================================================

CREATE TABLE IF NOT EXISTS experiments (
    experiment_id      UUID PRIMARY KEY,
    name               TEXT NOT NULL,
    description        TEXT DEFAULT '',
    dataset_name       TEXT DEFAULT 'custom',
    category           TEXT DEFAULT 'general',
    models             TEXT[] NOT NULL,
    status             TEXT NOT NULL DEFAULT 'queued', -- queued | running | done | completed_with_errors | cancelled
    total_prompts      INT NOT NULL DEFAULT 0,
    total_evaluations  INT NOT NULL DEFAULT 0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at       TIMESTAMPTZ
);

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS experiment_id UUID REFERENCES experiments(experiment_id) ON DELETE SET NULL;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS comparison_id TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'general';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS reference_answer TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS deterministic_check TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS temperature FLOAT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS max_tokens INT DEFAULT 1024;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ;

ALTER TABLE results ADD COLUMN IF NOT EXISTS provider TEXT;
ALTER TABLE results ADD COLUMN IF NOT EXISTS served_model TEXT;
ALTER TABLE results ADD COLUMN IF NOT EXISTS error_kind TEXT;
ALTER TABLE results ADD COLUMN IF NOT EXISTS error_message TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'uq_results_job_model'
    ) THEN
        ALTER TABLE results ADD CONSTRAINT uq_results_job_model UNIQUE (job_id, model);
    END IF;
END $$;

ALTER TABLE scores ADD COLUMN IF NOT EXISTS rationale TEXT;
ALTER TABLE scores ADD COLUMN IF NOT EXISTS judge_model TEXT;
ALTER TABLE scores ADD COLUMN IF NOT EXISTS deterministic_passed BOOLEAN;

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS severity TEXT NOT NULL DEFAULT 'warning';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'general';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS job_id UUID;

CREATE INDEX IF NOT EXISTS idx_jobs_experiment_id ON jobs(experiment_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(category);
CREATE INDEX IF NOT EXISTS idx_experiments_created_at ON experiments(created_at DESC);
