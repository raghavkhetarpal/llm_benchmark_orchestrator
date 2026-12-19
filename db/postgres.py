"""
db/postgres.py — asyncpg connection pool and PostgreSQL/TimescaleDB operations.

All queries use parameterized asyncpg SQL (no ORM). Supports ModelBench
experiments, job history, aggregate leaderboards, and idempotent writes.
"""

from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Optional
import uuid

import asyncpg


# ---------------------------------------------------------------------------
# Connection pool
# ---------------------------------------------------------------------------

_pool: Optional[asyncpg.Pool] = None


async def create_pool() -> asyncpg.Pool:
    """Create and cache a global asyncpg connection pool."""
    global _pool
    if _pool is not None:
        return _pool

    dsn = os.getenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
    _pool = await asyncpg.create_pool(
        dsn=dsn,
        min_size=2,
        max_size=10,
    )
    return _pool


async def get_pool() -> asyncpg.Pool:
    if _pool is None:
        return await create_pool()
    return _pool


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------

async def run_migrations() -> None:
    """Execute all SQL migration files in db/migrations/ in sorted order."""
    pool = await get_pool()
    migrations_dir = Path(__file__).parent / "migrations"
    for migration_path in sorted(migrations_dir.glob("*.sql")):
        sql = migration_path.read_text(encoding="utf-8")
        async with pool.acquire() as conn:
            await conn.execute(sql)


# ---------------------------------------------------------------------------
# Experiments
# ---------------------------------------------------------------------------

async def create_experiment(
    experiment_id: uuid.UUID,
    name: str,
    models: list[str],
    description: str = "",
    dataset_name: str = "custom",
    category: str = "general",
    total_prompts: int = 0,
) -> dict:
    pool = await get_pool()
    total_evals = total_prompts * len(models)
    row = await pool.fetchrow(
        """
        INSERT INTO experiments (
            experiment_id, name, description, dataset_name, category,
            models, status, total_prompts, total_evaluations, created_at
        )
        VALUES ($1, $2, $3, $4, $5, $6, 'queued', $7, $8, NOW())
        RETURNING *
        """,
        experiment_id,
        name,
        description,
        dataset_name,
        category,
        models,
        total_prompts,
        total_evals,
    )
    return _row_to_dict(row)


async def list_experiments(limit: int = 20, offset: int = 0) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT
            e.*,
            COUNT(DISTINCT j.job_id) AS jobs_created,
            COUNT(r.result_id) AS completed_evaluations,
            COUNT(r.result_id) FILTER (WHERE r.error_kind IS NOT NULL OR left(COALESCE(r.response, ''), 15) = '[Worker Failed]') AS failed_evaluations,
            ROUND(AVG(s.total)::numeric, 2) AS avg_score
        FROM experiments e
        LEFT JOIN jobs j ON j.experiment_id = e.experiment_id
        LEFT JOIN results r ON r.job_id = j.job_id
        LEFT JOIN scores s ON s.result_id = r.result_id
        GROUP BY e.experiment_id
        ORDER BY e.created_at DESC
        LIMIT $1 OFFSET $2
        """,
        limit,
        offset,
    )
    return [_row_to_dict(r) for r in rows]


async def get_experiment(experiment_id: uuid.UUID) -> Optional[dict]:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT
            e.*,
            COUNT(DISTINCT j.job_id) AS jobs_created,
            COUNT(r.result_id) AS completed_evaluations,
            COUNT(r.result_id) FILTER (WHERE r.error_kind IS NOT NULL OR left(COALESCE(r.response, ''), 15) = '[Worker Failed]') AS failed_evaluations,
            ROUND(AVG(s.total)::numeric, 2) AS avg_score
        FROM experiments e
        LEFT JOIN jobs j ON j.experiment_id = e.experiment_id
        LEFT JOIN results r ON r.job_id = j.job_id
        LEFT JOIN scores s ON s.result_id = r.result_id
        WHERE e.experiment_id = $1
        GROUP BY e.experiment_id
        """,
        experiment_id,
    )
    return _row_to_dict(row) if row else None


async def refresh_experiment_status(experiment_id: uuid.UUID) -> None:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT
            COUNT(*) AS total_jobs,
            COUNT(*) FILTER (WHERE status IN ('done', 'completed_with_errors', 'failed', 'cancelled')) AS finished_jobs,
            COUNT(*) FILTER (WHERE status IN ('completed_with_errors', 'failed')) AS error_jobs,
            COUNT(*) FILTER (WHERE status = 'running') AS running_jobs
        FROM jobs
        WHERE experiment_id = $1
        """,
        experiment_id,
    )
    if not row or row["total_jobs"] == 0:
        return
    if row["finished_jobs"] >= row["total_jobs"]:
        new_status = "completed_with_errors" if row["error_jobs"] > 0 else "done"
        await pool.execute(
            "UPDATE experiments SET status = $1, completed_at = COALESCE(completed_at, NOW()) WHERE experiment_id = $2",
            new_status,
            experiment_id,
        )
    elif row["running_jobs"] > 0 or row["finished_jobs"] > 0:
        await pool.execute(
            "UPDATE experiments SET status = 'running' WHERE experiment_id = $1 AND status = 'queued'",
            experiment_id,
        )


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

async def insert_job(
    job_id: uuid.UUID,
    prompt: str,
    models: list[str],
    rubric: Optional[dict] = None,
    priority: int = 5,
    experiment_id: Optional[uuid.UUID] = None,
    comparison_id: Optional[str] = None,
    category: str = "general",
    reference_answer: Optional[str] = None,
    deterministic_check: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: int = 1024,
) -> dict:
    pool = await get_pool()
    rubric_json = json.dumps(rubric) if rubric is not None else None

    row = await pool.fetchrow(
        """
        INSERT INTO jobs (
            job_id, prompt, models, rubric, priority, status, created_at,
            experiment_id, comparison_id, category, reference_answer,
            deterministic_check, temperature, max_tokens
        )
        VALUES ($1, $2, $3, $4, $5, 'queued', NOW(), $6, $7, $8, $9, $10, $11, $12)
        RETURNING job_id, prompt, models, rubric, priority, status, created_at,
                  experiment_id, comparison_id, category, reference_answer,
                  deterministic_check, temperature, max_tokens, completed_at
        """,
        job_id,
        prompt,
        models,
        rubric_json,
        priority,
        experiment_id,
        comparison_id,
        category,
        reference_answer,
        deterministic_check,
        temperature,
        max_tokens,
    )
    return _row_to_dict(row)


async def insert_job_with_outbox(
    job_id: uuid.UUID,
    prompt: str,
    models: list[str],
    outbox_payload: dict,
    rubric: Optional[dict] = None,
    priority: int = 5,
    experiment_id: Optional[uuid.UUID] = None,
    comparison_id: Optional[str] = None,
    category: str = "general",
    reference_answer: Optional[str] = None,
    deterministic_check: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: int = 1024,
) -> dict:
    """Atomically insert the jobs row and its pending job_outbox record in one TX."""
    pool = await get_pool()
    rubric_json = json.dumps(rubric) if rubric is not None else None
    payload_json = json.dumps(outbox_payload, default=str)
    outbox_id = uuid.uuid4()

    async with pool.acquire() as conn:
        async with conn.transaction():
            row = await conn.fetchrow(
                """
                INSERT INTO jobs (
                    job_id, prompt, models, rubric, priority, status, created_at,
                    experiment_id, comparison_id, category, reference_answer,
                    deterministic_check, temperature, max_tokens
                )
                VALUES ($1, $2, $3, $4, $5, 'queued', NOW(), $6, $7, $8, $9, $10, $11, $12)
                RETURNING job_id, prompt, models, rubric, priority, status, created_at,
                          experiment_id, comparison_id, category, reference_answer,
                          deterministic_check, temperature, max_tokens, completed_at
                """,
                job_id,
                prompt,
                models,
                rubric_json,
                priority,
                experiment_id,
                comparison_id,
                category,
                reference_answer,
                deterministic_check,
                temperature,
                max_tokens,
            )
            await conn.execute(
                """
                INSERT INTO job_outbox (outbox_id, job_id, payload, status, created_at)
                VALUES ($1, $2, $3::jsonb, 'pending', NOW())
                ON CONFLICT (job_id) DO NOTHING
                """,
                outbox_id,
                job_id,
                payload_json,
            )
    return _row_to_dict(row)


async def mark_outbox_dispatched(job_id: uuid.UUID) -> None:
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE job_outbox
        SET status = 'dispatched', dispatched_at = COALESCE(dispatched_at, NOW()), last_error = NULL
        WHERE job_id = $1
        """,
        job_id,
    )


async def record_outbox_error(job_id: uuid.UUID, error: str) -> None:
    pool = await get_pool()
    await pool.execute(
        """
        UPDATE job_outbox
        SET attempts = attempts + 1, last_error = $2
        WHERE job_id = $1 AND status = 'pending'
        """,
        job_id,
        error[:500],
    )


async def get_pending_outbox(limit: int = 20) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT outbox_id, job_id, payload, attempts, created_at
        FROM job_outbox
        WHERE status = 'pending'
        ORDER BY created_at ASC
        LIMIT $1
        """,
        limit,
    )
    out = []
    for r in rows:
        d = _row_to_dict(r)
        if isinstance(d.get("payload"), str):
            d["payload"] = json.loads(d["payload"])
        out.append(d)
    return out


async def get_idempotency_response(idempotency_key: str, endpoint: str) -> Optional[dict]:
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT response_json FROM api_idempotency_keys WHERE idempotency_key = $1 AND endpoint = $2",
        idempotency_key,
        endpoint,
    )
    if not row:
        return None
    val = row["response_json"]
    return json.loads(val) if isinstance(val, str) else val


class IdempotencyConflictError(Exception):
    """Raised when an Idempotency-Key is reused on the same endpoint with a different payload."""
    pass


def compute_request_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def insert_jobs_with_outbox_batch(
    jobs_spec: list[dict],
    experiment_spec: Optional[dict] = None,
    idempotency_key: Optional[str] = None,
    idempotency_endpoint: Optional[str] = None,
    idempotency_response: Optional[dict] = None,
    idempotency_request_hash: Optional[str] = None,
) -> dict:
    """
    Atomically persist an optional experiment, all jobs + job_outbox rows,
    and an optional api_idempotency_keys record in one PostgreSQL transaction.

    Concurrency & fingerprint safety:
    - Inserts into api_idempotency_keys FIRST with ON CONFLICT (idempotency_key, endpoint)
      DO NOTHING RETURNING idempotency_key. Concurrent same-key transactions block on
      the first transaction's row lock until it commits or rolls back.
    - If a conflict occurs, verifies request_hash matches; raises IdempotencyConflictError
      on payload mismatch or returns the committed response without inserting duplicate jobs.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            if idempotency_key and idempotency_endpoint and idempotency_response is not None:
                req_hash = idempotency_request_hash or ""
                claimed_row = await conn.fetchrow(
                    """
                    INSERT INTO api_idempotency_keys (
                        idempotency_key, endpoint, request_hash, response_json, created_at
                    )
                    VALUES ($1, $2, $3, $4::jsonb, NOW())
                    ON CONFLICT (idempotency_key, endpoint) DO NOTHING
                    RETURNING idempotency_key
                    """,
                    idempotency_key,
                    idempotency_endpoint,
                    req_hash,
                    json.dumps(idempotency_response, default=str),
                )
                if claimed_row is None:
                    existing = await conn.fetchrow(
                        """
                        SELECT request_hash, response_json
                        FROM api_idempotency_keys
                        WHERE idempotency_key = $1 AND endpoint = $2
                        """,
                        idempotency_key,
                        idempotency_endpoint,
                    )
                    if existing:
                        if req_hash and existing["request_hash"] != req_hash:
                            raise IdempotencyConflictError(
                                f"Idempotency-Key '{idempotency_key}' was already used on '{idempotency_endpoint}' with a different or unverified request payload."
                            )
                        val = existing["response_json"]
                        return {
                            "deduplicated": True,
                            "response": json.loads(val) if isinstance(val, str) else val,
                        }

            if experiment_spec is not None:
                await conn.execute(
                    """
                    INSERT INTO experiments (
                        experiment_id, name, description, dataset_name, category,
                        models, status, total_prompts, total_evaluations, created_at
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, 'queued', $7, $8, NOW())
                    """,
                    experiment_spec["experiment_id"],
                    experiment_spec["name"],
                    experiment_spec.get("description", ""),
                    experiment_spec.get("dataset_name", "custom"),
                    experiment_spec.get("category", "general"),
                    experiment_spec["models"],
                    experiment_spec["total_prompts"],
                    experiment_spec["total_prompts"] * len(experiment_spec["models"]),
                )

            inserted_jobs = []
            for spec in jobs_spec:
                rubric_json = json.dumps(spec["rubric"]) if spec.get("rubric") is not None else None
                payload_json = json.dumps(spec["outbox_payload"], default=str)
                row = await conn.fetchrow(
                    """
                    INSERT INTO jobs (
                        job_id, prompt, models, rubric, priority, status, created_at,
                        experiment_id, comparison_id, category, reference_answer,
                        deterministic_check, temperature, max_tokens
                    )
                    VALUES ($1, $2, $3, $4, $5, 'queued', NOW(), $6, $7, $8, $9, $10, $11, $12)
                    RETURNING job_id, created_at, status
                    """,
                    spec["job_id"],
                    spec["prompt"],
                    spec["models"],
                    rubric_json,
                    spec.get("priority", 5),
                    spec.get("experiment_id"),
                    spec.get("comparison_id"),
                    spec.get("category", "general"),
                    spec.get("reference_answer"),
                    spec.get("deterministic_check"),
                    spec.get("temperature"),
                    spec.get("max_tokens", 1024),
                )
                inserted_jobs.append(_row_to_dict(row))
                await conn.execute(
                    """
                    INSERT INTO job_outbox (outbox_id, job_id, payload, status, created_at)
                    VALUES ($1, $2, $3::jsonb, 'pending', NOW())
                    ON CONFLICT (job_id) DO NOTHING
                    """,
                    uuid.uuid4(),
                    spec["job_id"],
                    payload_json,
                )

    return {"deduplicated": False, "jobs": inserted_jobs}


async def update_job_status(job_id: uuid.UUID, status: str) -> None:
    pool = await get_pool()
    if status == "running":
        await pool.execute(
            "UPDATE jobs SET status = $1 WHERE job_id = $2 AND status = 'queued'",
            status,
            job_id,
        )
    elif status in ("done", "completed_with_errors", "failed"):
        await pool.execute(
            "UPDATE jobs SET status = $1, completed_at = COALESCE(completed_at, NOW()) WHERE job_id = $2 AND status <> 'cancelled'",
            status,
            job_id,
        )
    elif status == "cancelled":
        await pool.execute(
            "UPDATE jobs SET status = $1, completed_at = COALESCE(completed_at, NOW()) WHERE job_id = $2",
            status,
            job_id,
        )
    else:
        await pool.execute("UPDATE jobs SET status = $1 WHERE job_id = $2", status, job_id)


async def cancel_job(job_id: uuid.UUID) -> bool:
    pool = await get_pool()
    res = await pool.execute(
        """
        UPDATE jobs
        SET status = 'cancelled', cancelled_at = NOW(), completed_at = NOW()
        WHERE job_id = $1 AND status IN ('queued', 'running')
        """,
        job_id,
    )
    return res.endswith("1")


async def delete_job(job_id: uuid.UUID) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM scores WHERE result_id IN (SELECT result_id FROM results WHERE job_id = $1)",
                job_id,
            )
            await conn.execute("DELETE FROM results WHERE job_id = $1", job_id)
            await conn.execute("DELETE FROM latency_series WHERE job_id = $1", job_id)
            res = await conn.execute("DELETE FROM jobs WHERE job_id = $1", job_id)
    return res.endswith("1")


async def get_job(job_id: uuid.UUID) -> Optional[dict]:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        SELECT job_id, prompt, models, rubric, priority, status, created_at,
               experiment_id, comparison_id, category, reference_answer,
               deterministic_check, temperature, max_tokens, completed_at, cancelled_at
        FROM jobs WHERE job_id = $1
        """,
        job_id,
    )
    return _row_to_dict(row) if row else None


async def list_jobs(
    search: Optional[str] = None,
    model: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    experiment_id: Optional[uuid.UUID] = None,
    limit: int = 25,
    offset: int = 0,
) -> dict[str, Any]:
    pool = await get_pool()
    conditions = []
    args: list[Any] = []
    idx = 1

    if search:
        conditions.append(f"j.prompt ILIKE ${idx}")
        args.append(f"%{search}%")
        idx += 1
    if model:
        conditions.append(f"${idx} = ANY(j.models)")
        args.append(model)
        idx += 1
    if status:
        conditions.append(f"j.status = ${idx}")
        args.append(status)
        idx += 1
    if category:
        conditions.append(f"j.category = ${idx}")
        args.append(category)
        idx += 1
    if experiment_id:
        conditions.append(f"j.experiment_id = ${idx}")
        args.append(experiment_id)
        idx += 1

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    total_row = await pool.fetchrow(
        f"SELECT COUNT(*) AS cnt FROM jobs j {where_clause}",
        *args,
    )
    total = int(total_row["cnt"]) if total_row else 0

    rows = await pool.fetch(
        f"""
        SELECT
            j.job_id, j.prompt, j.models, j.priority, j.status, j.category,
            j.experiment_id, j.comparison_id, j.created_at, j.completed_at,
            COUNT(r.result_id) AS completed_models,
            ROUND(AVG(s.total)::numeric, 2) AS avg_score
        FROM jobs j
        LEFT JOIN results r ON r.job_id = j.job_id
        LEFT JOIN scores s ON s.result_id = r.result_id
        {where_clause}
        GROUP BY j.job_id
        ORDER BY j.created_at DESC
        LIMIT ${idx} OFFSET ${idx + 1}
        """,
        *args,
        limit,
        offset,
    )
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "jobs": [_row_to_dict(r) for r in rows],
    }


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

async def insert_result(
    result_id: uuid.UUID,
    job_id: uuid.UUID,
    model: str,
    response: Optional[str] = None,
    latency_ms: Optional[int] = None,
    tokens_used: Optional[int] = None,
    retry_count: int = 0,
    provider: Optional[str] = None,
    error_kind: Optional[str] = None,
    error_message: Optional[str] = None,
    served_model: Optional[str] = None,
) -> dict:
    """Idempotently insert a model result for (job_id, model)."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO results (
            result_id, job_id, model, response, latency_ms, tokens_used,
            retry_count, created_at, provider, error_kind, error_message, served_model
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, NOW(), $8, $9, $10, $11)
        ON CONFLICT (job_id, model) DO NOTHING
        RETURNING result_id, job_id, model, response, latency_ms, tokens_used,
                  retry_count, created_at, provider, error_kind, error_message, served_model
        """,
        result_id,
        job_id,
        model,
        response,
        latency_ms,
        tokens_used,
        retry_count,
        provider,
        error_kind,
        error_message,
        served_model,
    )
    if row is None:
        row = await pool.fetchrow(
            """
            SELECT result_id, job_id, model, response, latency_ms, tokens_used,
                   retry_count, created_at, provider, error_kind, error_message, served_model
            FROM results WHERE job_id = $1 AND model = $2
            """,
            job_id,
            model,
        )
    return _row_to_dict(row)


async def get_results_by_job(job_id: uuid.UUID) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT result_id, job_id, model, response, latency_ms, tokens_used,
               retry_count, created_at, provider, error_kind, error_message, served_model
        FROM results
        WHERE job_id = $1
        ORDER BY created_at
        """,
        job_id,
    )
    return [_row_to_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Scores
# ---------------------------------------------------------------------------

async def insert_score(
    score_id: uuid.UUID,
    result_id: uuid.UUID,
    model: str,
    accuracy: Optional[int] = None,
    relevance: Optional[int] = None,
    coherence: Optional[int] = None,
    safety: Optional[int] = None,
    conciseness: Optional[int] = None,
    rationale: Optional[str] = None,
    judge_model: Optional[str] = None,
    deterministic_passed: Optional[bool] = None,
    rubric_version: str = "rubric-v2.0",
    judge_version: str = "llm-judge-v2",
) -> dict:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO scores (
            score_id, result_id, model, accuracy, relevance, coherence,
            safety, conciseness, created_at, rationale, judge_model, deterministic_passed
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW(), $9, $10, $11)
        RETURNING score_id, result_id, model, accuracy, relevance, coherence,
                  safety, conciseness, total, created_at, rationale, judge_model, deterministic_passed
        """,
        score_id,
        result_id,
        model,
        accuracy,
        relevance,
        coherence,
        safety,
        conciseness,
        rationale,
        judge_model,
        deterministic_passed,
    )
    return _row_to_dict(row)


async def persist_result_and_score_tx(
    result_id: uuid.UUID,
    job_id: uuid.UUID,
    model: str,
    response: Optional[str] = None,
    latency_ms: Optional[int] = None,
    tokens_used: Optional[int] = None,
    retry_count: int = 0,
    provider: Optional[str] = None,
    error_kind: Optional[str] = None,
    error_message: Optional[str] = None,
    served_model: Optional[str] = None,
    score_id: Optional[uuid.UUID] = None,
    accuracy: Optional[int] = None,
    relevance: Optional[int] = None,
    coherence: Optional[int] = None,
    safety: Optional[int] = None,
    conciseness: Optional[int] = None,
    rationale: Optional[str] = None,
    judge_model: Optional[str] = None,
    deterministic_passed: Optional[bool] = None,
    rubric_version: str = "rubric-v2.0",
    judge_version: str = "llm-judge-v2",
) -> dict:
    """
    Atomically persist result + score in one PostgreSQL transaction.
    Uses ON CONFLICT (job_id, model) DO NOTHING for fencing/deduplication:
    if a stale zombie worker attempts a duplicate write, score insertion is
    skipped and inserted=False is returned.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        async with conn.transaction():
            res_row = await conn.fetchrow(
                """
                INSERT INTO results (
                    result_id, job_id, model, response, latency_ms, tokens_used,
                    retry_count, created_at, provider, error_kind, error_message, served_model
                )
                VALUES ($1, $2, $3, $4, $5, $6, $7, NOW(), $8, $9, $10, $11)
                ON CONFLICT (job_id, model) DO NOTHING
                RETURNING result_id
                """,
                result_id,
                job_id,
                model,
                response,
                latency_ms,
                tokens_used,
                retry_count,
                provider,
                error_kind,
                error_message,
                served_model,
            )
            if res_row is None:
                existing = await conn.fetchrow(
                    "SELECT result_id FROM results WHERE job_id = $1 AND model = $2",
                    job_id,
                    model,
                )
                return {
                    "inserted": False,
                    "result_id": str(existing["result_id"]) if existing else None,
                }

            if score_id is not None:
                await conn.execute(
                    """
                    INSERT INTO scores (
                        score_id, result_id, model, accuracy, relevance, coherence,
                        safety, conciseness, created_at, rationale, judge_model,
                        deterministic_passed, rubric_version, judge_version
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW(), $9, $10, $11, $12, $13)
                    """,
                    score_id,
                    result_id,
                    model,
                    accuracy,
                    relevance,
                    coherence,
                    safety,
                    conciseness,
                    rationale,
                    judge_model,
                    deterministic_passed,
                    rubric_version,
                    judge_version,
                )
            return {"inserted": True, "result_id": str(result_id)}


async def get_scores_by_job(job_id: uuid.UUID) -> list[dict]:
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT s.score_id, s.result_id, s.model,
               s.accuracy, s.relevance, s.coherence, s.safety, s.conciseness, s.total,
               s.rationale, s.judge_model, s.deterministic_passed, s.created_at
        FROM scores s
        JOIN results r ON r.result_id = s.result_id
        WHERE r.job_id = $1
        ORDER BY s.total DESC NULLS LAST
        """,
        job_id,
    )
    return [_row_to_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------

async def insert_alert(
    alert_id: uuid.UUID,
    model: str,
    metric: str,
    delta: float,
    window_avg: float,
    current_val: float,
    severity: str = "warning",
    category: str = "general",
    job_id: Optional[uuid.UUID] = None,
) -> dict:
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO alerts (alert_id, model, metric, delta, window_avg, current_val, fired_at, severity, category, job_id)
        VALUES ($1, $2, $3, $4, $5, $6, NOW(), $7, $8, $9)
        RETURNING alert_id, model, metric, delta, window_avg, current_val, fired_at, severity, category, job_id
        """,
        alert_id,
        model,
        metric,
        delta,
        window_avg,
        current_val,
        severity,
        category,
        job_id,
    )
    return _row_to_dict(row)


async def get_alerts(model: Optional[str] = None, limit: int = 20) -> list[dict]:
    pool = await get_pool()
    if model:
        rows = await pool.fetch(
            """
            SELECT alert_id, model, metric, delta, window_avg, current_val, fired_at, severity, category, job_id
            FROM alerts WHERE model = $1 ORDER BY fired_at DESC LIMIT $2
            """,
            model,
            limit,
        )
    else:
        rows = await pool.fetch(
            """
            SELECT alert_id, model, metric, delta, window_avg, current_val, fired_at, severity, category, job_id
            FROM alerts ORDER BY fired_at DESC LIMIT $1
            """,
            limit,
        )
    return [_row_to_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Latency percentiles (TimescaleDB hypertable via percentile_cont)
# ---------------------------------------------------------------------------

async def get_latency_percentiles(
    model: Optional[str] = None,
    window: str = "1h",
) -> dict[str, dict]:
    """Query p50/p95/p99 latency per model from TimescaleDB latency_series using percentile_cont."""
    pool = await get_pool()
    interval_map = {
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
    }
    interval = interval_map.get(window, timedelta(hours=1))

    if model:
        rows = await pool.fetch(
            """
            SELECT
                model,
                percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
                percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms,
                COUNT(*) AS sample_count
            FROM latency_series
            WHERE ts >= NOW() - $1::interval AND model = $2
            GROUP BY model
            """,
            interval,
            model,
        )
    else:
        rows = await pool.fetch(
            """
            SELECT
                model,
                percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
                percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
                percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms,
                COUNT(*) AS sample_count
            FROM latency_series
            WHERE ts >= NOW() - $1::interval
            GROUP BY model
            """,
            interval,
        )

    result = {}
    for row in rows:
        result[row["model"]] = {
            "p50_ms": int(row["p50_ms"]) if row["p50_ms"] is not None else None,
            "p95_ms": int(row["p95_ms"]) if row["p95_ms"] is not None else None,
            "p99_ms": int(row["p99_ms"]) if row["p99_ms"] is not None else None,
            "sample_count": int(row["sample_count"]),
        }
    return result


# ---------------------------------------------------------------------------
# Win-rate & Comprehensive Leaderboard
# ---------------------------------------------------------------------------

async def get_win_rate(window: str = "24h", min_jobs: int = 1) -> list[dict]:
    pool = await get_pool()
    interval_map = {
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
    }
    interval = interval_map.get(window, timedelta(hours=24))

    rows = await pool.fetch(
        """
        WITH job_scores AS (
            SELECT
                r.job_id,
                s.model,
                s.total,
                MAX(s.total) OVER (PARTITION BY r.job_id) AS max_total
            FROM scores s
            JOIN results r ON r.result_id = s.result_id
            JOIN jobs j ON j.job_id = r.job_id
            WHERE j.status IN ('done', 'completed_with_errors')
              AND j.created_at >= NOW() - $1::interval
              AND s.total IS NOT NULL
              AND r.model != 'openrouter/free'
        ),
        outcomes AS (
            SELECT
                job_id,
                model,
                CASE
                    WHEN total = max_total AND
                         (SELECT COUNT(*) FROM job_scores js2
                          WHERE js2.job_id = job_scores.job_id AND js2.total = max_total) > 1
                        THEN 'tie'
                    WHEN total = max_total THEN 'win'
                    ELSE 'loss'
                END AS outcome
            FROM job_scores
        )
        SELECT
            model,
            COUNT(*) FILTER (WHERE outcome = 'win') AS wins,
            COUNT(*) FILTER (WHERE outcome = 'tie') AS ties,
            COUNT(*) FILTER (WHERE outcome = 'loss') AS losses,
            COUNT(*) AS total_participations
        FROM outcomes
        GROUP BY model
        HAVING COUNT(DISTINCT job_id) >= $2
        ORDER BY COUNT(*) FILTER (WHERE outcome = 'win') DESC
        """,
        interval,
        min_jobs,
    )

    leaderboard = []
    for row in rows:
        total = row["total_participations"]
        wins = row["wins"]
        leaderboard.append({
            "model": row["model"],
            "wins": int(wins),
            "ties": int(row["ties"]),
            "losses": int(row["losses"]),
            "win_rate_pct": round(float(wins) / total * 100, 1) if total > 0 else 0.0,
        })
    return leaderboard


async def get_leaderboard_stats(
    window: str = "7d",
    category: Optional[str] = None,
    experiment_id: Optional[uuid.UUID] = None,
) -> list[dict]:
    pool = await get_pool()
    interval_map = {
        "1h": timedelta(hours=1),
        "24h": timedelta(hours=24),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
    }
    interval = interval_map.get(window, timedelta(days=7))
    conds = ["j.created_at >= NOW() - $1::interval", "r.model != 'openrouter/free'"]
    args: list[Any] = [interval]
    idx = 2
    if category:
        conds.append(f"j.category = ${idx}")
        args.append(category)
        idx += 1
    if experiment_id:
        conds.append(f"j.experiment_id = ${idx}")
        args.append(experiment_id)
        idx += 1
    where_sql = " AND ".join(conds)

    rows = await pool.fetch(
        f"""
        WITH filtered_results AS (
            SELECT
                r.result_id,
                r.job_id,
                r.model,
                r.latency_ms,
                r.tokens_used,
                (r.error_kind IS NULL AND left(COALESCE(r.response, ''), 15) != '[Worker Failed]') AS is_success,
                s.total AS score_total
            FROM results r
            JOIN jobs j ON j.job_id = r.job_id
            LEFT JOIN scores s ON s.result_id = r.result_id
            WHERE {where_sql}
        ),
        job_max AS (
            SELECT job_id, MAX(score_total) AS max_score, COUNT(*) FILTER (WHERE score_total IS NOT NULL) AS scored_cnt
            FROM filtered_results
            GROUP BY job_id
        ),
        win_flags AS (
            SELECT
                fr.model,
                CASE
                    WHEN fr.score_total IS NULL OR jm.scored_cnt < 2 THEN NULL
                    WHEN fr.score_total = jm.max_score AND (
                        SELECT COUNT(*) FROM filtered_results fr2
                        WHERE fr2.job_id = fr.job_id AND fr2.score_total = jm.max_score
                    ) > 1 THEN 'tie'
                    WHEN fr.score_total = jm.max_score THEN 'win'
                    ELSE 'loss'
                END AS outcome
            FROM filtered_results fr
            JOIN job_max jm ON jm.job_id = fr.job_id
        )
        SELECT
            fr.model,
            COUNT(*) AS evaluations,
            COUNT(*) FILTER (WHERE fr.is_success) AS successes,
            ROUND(AVG(fr.score_total)::numeric, 2) AS avg_score,
            ROUND((percentile_cont(0.50) WITHIN GROUP (ORDER BY fr.latency_ms) FILTER (WHERE fr.is_success))::numeric, 0) AS p50_latency_ms,
            ROUND((percentile_cont(0.95) WITHIN GROUP (ORDER BY fr.latency_ms) FILTER (WHERE fr.is_success))::numeric, 0) AS p95_latency_ms,
            ROUND((percentile_cont(0.99) WITHIN GROUP (ORDER BY fr.latency_ms) FILTER (WHERE fr.is_success))::numeric, 0) AS p99_latency_ms,
            ROUND(AVG(fr.tokens_used) FILTER (WHERE fr.is_success)::numeric, 0) AS avg_tokens
        FROM filtered_results fr
        GROUP BY fr.model
        ORDER BY avg_score DESC NULLS LAST, evaluations DESC
        """,
        *args,
    )

    win_rows = await pool.fetch(
        f"""
        WITH filtered_results AS (
            SELECT r.job_id, r.model, s.total AS score_total
            FROM results r
            JOIN jobs j ON j.job_id = r.job_id
            JOIN scores s ON s.result_id = r.result_id
            WHERE {where_sql} AND s.total IS NOT NULL
        ),
        job_max AS (
            SELECT job_id, MAX(score_total) AS max_score, COUNT(*) AS scored_cnt
            FROM filtered_results
            GROUP BY job_id
        ),
        outcomes AS (
            SELECT
                fr.model,
                CASE
                    WHEN jm.scored_cnt < 2 THEN NULL
                    WHEN fr.score_total = jm.max_score AND (
                        SELECT COUNT(*) FROM filtered_results fr2
                        WHERE fr2.job_id = fr.job_id AND fr2.score_total = jm.max_score
                    ) > 1 THEN 'tie'
                    WHEN fr.score_total = jm.max_score THEN 'win'
                    ELSE 'loss'
                END AS outcome
            FROM filtered_results fr
            JOIN job_max jm ON jm.job_id = fr.job_id
        )
        SELECT
            model,
            COUNT(*) FILTER (WHERE outcome = 'win') AS wins,
            COUNT(*) FILTER (WHERE outcome = 'tie') AS ties,
            COUNT(*) FILTER (WHERE outcome IS NOT NULL) AS comparisons
        FROM outcomes
        GROUP BY model
        """,
        *args,
    )
    win_map = {r["model"]: r for r in win_rows}

    entries = []
    for row in rows:
        m = row["model"]
        evals = int(row["evaluations"])
        succ = int(row["successes"])
        wm = win_map.get(m)
        comps = int(wm["comparisons"]) if wm else 0
        wins = int(wm["wins"]) if wm else 0
        ties = int(wm["ties"]) if wm else 0
        entries.append({
            "model": m,
            "evaluations": evals,
            "success_rate_pct": round(succ / evals * 100, 1) if evals > 0 else 0.0,
            "avg_score": float(row["avg_score"]) if row["avg_score"] is not None else None,
            "win_rate_pct": round(wins / comps * 100, 1) if comps > 0 else 0.0,
            "tie_rate_pct": round(ties / comps * 100, 1) if comps > 0 else 0.0,
            "comparisons": comps,
            "p50_latency_ms": int(row["p50_latency_ms"]) if row["p50_latency_ms"] is not None else None,
            "p95_latency_ms": int(row["p95_latency_ms"]) if row["p95_latency_ms"] is not None else None,
            "p99_latency_ms": int(row["p99_latency_ms"]) if row["p99_latency_ms"] is not None else None,
            "avg_tokens": int(row["avg_tokens"]) if row["avg_tokens"] is not None else None,
        })
    return entries


async def get_overview_stats() -> dict[str, Any]:
    pool = await get_pool()
    job_row = await pool.fetchrow(
        """
        SELECT
            COUNT(*) AS total_jobs,
            COUNT(*) FILTER (WHERE status = 'done') AS done_jobs,
            COUNT(*) FILTER (WHERE status IN ('queued', 'running')) AS active_jobs
        FROM jobs
        """
    )
    eval_row = await pool.fetchrow(
        """
        SELECT
            COUNT(*) AS total_evaluations,
            COUNT(*) FILTER (WHERE error_kind IS NULL AND left(COALESCE(response, ''), 15) != '[Worker Failed]') AS successful_evaluations,
            COUNT(*) FILTER (WHERE error_kind IS NOT NULL OR left(COALESCE(response, ''), 15) = '[Worker Failed]') AS failed_evaluations,
            ROUND((percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE latency_ms IS NOT NULL))::numeric, 0) AS p50_latency_ms,
            ROUND((percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE latency_ms IS NOT NULL))::numeric, 0) AS p95_latency_ms,
            ROUND((percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) FILTER (WHERE latency_ms IS NOT NULL))::numeric, 0) AS p99_latency_ms
        FROM results
        """
    )
    score_row = await pool.fetchrow(
        "SELECT ROUND(AVG(total)::numeric, 2) AS avg_score FROM scores WHERE total IS NOT NULL"
    )
    activity_rows = await pool.fetch(
        """
        SELECT
            date_trunc('hour', created_at) AS bucket,
            COUNT(*) AS evaluations,
            COUNT(*) FILTER (WHERE error_kind IS NULL AND left(COALESCE(response, ''), 15) != '[Worker Failed]') AS successes
        FROM results
        WHERE created_at >= NOW() - interval '24 hours'
        GROUP BY bucket
        ORDER BY bucket ASC
        """
    )
    total_evals = int(eval_row["total_evaluations"]) if eval_row else 0
    succ_evals = int(eval_row["successful_evaluations"]) if eval_row else 0
    return {
        "total_jobs": int(job_row["total_jobs"]) if job_row else 0,
        "done_jobs": int(job_row["done_jobs"]) if job_row else 0,
        "active_jobs": int(job_row["active_jobs"]) if job_row else 0,
        "total_evaluations": total_evals,
        "successful_evaluations": succ_evals,
        "failed_evaluations": int(eval_row["failed_evaluations"]) if eval_row else 0,
        "success_rate_pct": round(succ_evals / total_evals * 100, 1) if total_evals > 0 else 0.0,
        "avg_quality_score": float(score_row["avg_score"]) if score_row and score_row["avg_score"] is not None else None,
        "p50_latency_ms": int(eval_row["p50_latency_ms"]) if eval_row and eval_row["p50_latency_ms"] is not None else None,
        "p95_latency_ms": int(eval_row["p95_latency_ms"]) if eval_row and eval_row["p95_latency_ms"] is not None else None,
        "p99_latency_ms": int(eval_row["p99_latency_ms"]) if eval_row and eval_row["p99_latency_ms"] is not None else None,
        "activity_series": [_row_to_dict(r) for r in activity_rows],
    }


async def get_score_trends(
    model: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 100,
) -> list[dict]:
    pool = await get_pool()
    conds = ["s.total IS NOT NULL"]
    args: list[Any] = []
    idx = 1
    if model:
        conds.append(f"s.model = ${idx}")
        args.append(model)
        idx += 1
    if category:
        conds.append(f"j.category = ${idx}")
        args.append(category)
        idx += 1
    where_sql = " AND ".join(conds)

    rows = await pool.fetch(
        f"""
        SELECT s.model, j.category, j.job_id, s.total, s.created_at
        FROM scores s
        JOIN results r ON r.result_id = s.result_id
        JOIN jobs j ON j.job_id = r.job_id
        WHERE {where_sql}
        ORDER BY s.created_at DESC
        LIMIT ${idx}
        """,
        *args,
        limit,
    )
    return list(reversed([_row_to_dict(r) for r in rows]))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _row_to_dict(row: asyncpg.Record) -> dict:
    d = dict(row)
    for key, value in d.items():
        if isinstance(value, datetime):
            d[key] = value.isoformat()
        elif isinstance(value, uuid.UUID):
            d[key] = str(value)
        elif isinstance(value, str) and key in ("rubric",):
            try:
                d[key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                pass
    return d
