-- =============================================================================
-- ModelBench Schema Migration (003_versioning.sql)
-- Idempotent upgrade: explicit dataset, rubric, and judge versioning metadata
-- for reproducible benchmark comparisons.
-- =============================================================================

ALTER TABLE experiments ADD COLUMN IF NOT EXISTS dataset_version TEXT NOT NULL DEFAULT '1.0.0';
ALTER TABLE scores ADD COLUMN IF NOT EXISTS rubric_version TEXT NOT NULL DEFAULT 'rubric-v2.0';
ALTER TABLE scores ADD COLUMN IF NOT EXISTS judge_version TEXT NOT NULL DEFAULT 'llm-judge-v2';
