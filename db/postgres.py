"""
db/postgres.py — asyncpg connection pool and PostgreSQL operations.

All functions use asyncpg (no SQLAlchemy). JSON parsing uses json.loads().
"""

import json
import os
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Optional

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

    dsn = os.getenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5432/orchestrator")
    _pool = await asyncpg.create_pool(
        dsn=dsn,
        min_size=2,
        max_size=10,
    )
    return _pool


async def get_pool() -> asyncpg.Pool:
    """Return the existing pool or create one."""
    if _pool is None:
        return await create_pool()
    return _pool


async def close_pool() -> None:
    """Gracefully close the connection pool."""
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------

async def run_migrations() -> None:
    """Execute the 001_initial.sql migration file against the database."""
    pool = await get_pool()

    migration_path = Path(__file__).parent / "migrations" / "001_initial.sql"
    sql = migration_path.read_text(encoding="utf-8")

    async with pool.acquire() as conn:
        await conn.execute(sql)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

async def insert_job(
    job_id: uuid.UUID,
    prompt: str,
    models: list[str],
    rubric: Optional[dict] = None,
    priority: int = 5,
) -> dict:
    """Insert a new benchmark job and return it as a dict."""
    pool = await get_pool()

    rubric_json = json.dumps(rubric) if rubric is not None else None

    row = await pool.fetchrow(
        """
        INSERT INTO jobs (job_id, prompt, models, rubric, priority, status, created_at)
        VALUES ($1, $2, $3, $4, $5, 'queued', NOW())
        RETURNING job_id, prompt, models, rubric, priority, status, created_at
        """,
        job_id,
        prompt,
        models,
        rubric_json,
        priority,
    )
    return _row_to_dict(row)


async def update_job_status(job_id: uuid.UUID, status: str) -> None:
    """Update a job's status (queued | running | done | failed | completed_with_errors)."""
    pool = await get_pool()
    if status == "running":
        # Only transition to running if it is currently queued, 
        # to prevent overwriting 'done' or other states if models finish out of order.
        await pool.execute(
            "UPDATE jobs SET status = $1 WHERE job_id = $2 AND status = 'queued'",
            status,
            job_id,
        )
    else:
        await pool.execute(
            "UPDATE jobs SET status = $1 WHERE job_id = $2",
            status,
            job_id,
        )


async def get_job(job_id: uuid.UUID) -> Optional[dict]:
    """Fetch a single job by ID."""
    pool = await get_pool()
    row = await pool.fetchrow(
        "SELECT job_id, prompt, models, rubric, priority, status, created_at FROM jobs WHERE job_id = $1",
        job_id,
    )
    if row is None:
        return None
    return _row_to_dict(row)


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
) -> dict:
    """Insert a model result for a benchmark job."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO results (result_id, job_id, model, response, latency_ms, tokens_used, retry_count, created_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, NOW())
        RETURNING result_id, job_id, model, response, latency_ms, tokens_used, retry_count, created_at
        """,
        result_id,
        job_id,
        model,
        response,
        latency_ms,
        tokens_used,
        retry_count,
    )
    return _row_to_dict(row)


async def get_results_by_job(job_id: uuid.UUID) -> list[dict]:
    """Fetch all results for a given job."""
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT result_id, job_id, model, response, latency_ms, tokens_used, retry_count, created_at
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
) -> dict:
    """Insert a score breakdown for a result."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO scores (score_id, result_id, model, accuracy, relevance, coherence, safety, conciseness, created_at)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8, NOW())
        RETURNING score_id, result_id, model, accuracy, relevance, coherence, safety, conciseness, total, created_at
        """,
        score_id,
        result_id,
        model,
        accuracy,
        relevance,
        coherence,
        safety,
        conciseness,
    )
    return _row_to_dict(row)


async def get_scores_by_job(job_id: uuid.UUID) -> list[dict]:
    """Fetch all scores for a given job (joined through results)."""
    pool = await get_pool()
    rows = await pool.fetch(
        """
        SELECT s.score_id, s.result_id, s.model,
               s.accuracy, s.relevance, s.coherence, s.safety, s.conciseness, s.total,
               s.created_at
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
) -> dict:
    """Insert a regression alert."""
    pool = await get_pool()
    row = await pool.fetchrow(
        """
        INSERT INTO alerts (alert_id, model, metric, delta, window_avg, current_val, fired_at)
        VALUES ($1, $2, $3, $4, $5, $6, NOW())
        RETURNING alert_id, model, metric, delta, window_avg, current_val, fired_at
        """,
        alert_id,
        model,
        metric,
        delta,
        window_avg,
        current_val,
    )
    return _row_to_dict(row)


async def get_alerts(
    model: Optional[str] = None,
    limit: int = 20,
) -> list[dict]:
    """Fetch recent alerts, optionally filtered by model."""
    pool = await get_pool()

    if model:
        rows = await pool.fetch(
            """
            SELECT alert_id, model, metric, delta, window_avg, current_val, fired_at
            FROM alerts
            WHERE model = $1
            ORDER BY fired_at DESC
            LIMIT $2
            """,
            model,
            limit,
        )
    else:
        rows = await pool.fetch(
            """
            SELECT alert_id, model, metric, delta, window_avg, current_val, fired_at
            FROM alerts
            ORDER BY fired_at DESC
            LIMIT $1
            """,
            limit,
        )
    return [_row_to_dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Latency percentiles (TimescaleDB)
# ---------------------------------------------------------------------------

async def get_latency_percentiles(
    model: Optional[str] = None,
    window: str = "1h",
) -> dict[str, dict]:
    """
    Query p50/p99 latency per model over a time window using TimescaleDB
    percentile_agg() for performance. Falls back to percentile_cont if the
    toolkit extension is not installed.

    Returns: {model: {p50_ms, p99_ms, sample_count}}
    """
    pool = await get_pool()

    interval_map = {
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
    }
    interval = interval_map.get(window, timedelta(hours=1))

    if model:
        rows = await pool.fetch(
            """
            SELECT
                model,
                percentile_cont(0.50) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
                percentile_cont(0.99) WITHIN GROUP (ORDER BY latency_ms) AS p99_ms,
                COUNT(*) AS sample_count
            FROM latency_series
            WHERE ts >= NOW() - $1::interval
              AND model = $2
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
            "p99_ms": int(row["p99_ms"]) if row["p99_ms"] is not None else None,
            "sample_count": int(row["sample_count"]),
        }
    return result


# ---------------------------------------------------------------------------
# Win-rate leaderboard
# ---------------------------------------------------------------------------

async def get_win_rate(
    window: str = "24h",
    min_jobs: int = 5,
) -> list[dict]:
    """
    Compute win-rate leaderboard across completed jobs within a time window.

    For each job, the model with the highest total score is the winner.
    Returns a sorted list of {model, wins, ties, losses, win_rate_pct}.
    """
    pool = await get_pool()

    interval_map = {
        "15m": timedelta(minutes=15),
        "1h": timedelta(hours=1),
        "6h": timedelta(hours=6),
        "24h": timedelta(hours=24),
    }
    interval = interval_map.get(window, timedelta(hours=24))

    # Step 1: For each job, find each model's total score and the max score
    rows = await pool.fetch(
        """
        WITH job_scores AS (
            SELECT
                r.job_id,
                s.model,
                s.total,
                MAX(s.total) OVER (PARTITION BY r.job_id) AS max_total,
                COUNT(*) OVER (PARTITION BY r.job_id, s.total
                               ORDER BY s.total DESC) AS models_at_max
            FROM scores s
            JOIN results r ON r.result_id = s.result_id
            JOIN jobs j ON j.job_id = r.job_id
            WHERE j.status = 'done'
              AND j.created_at >= NOW() - $1::interval
              AND s.total IS NOT NULL
        ),
        outcomes AS (
            SELECT
                job_id,
                model,
                total,
                max_total,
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _row_to_dict(row: asyncpg.Record) -> dict:
    """Convert an asyncpg Record to a plain dict with JSON-safe values."""
    d = dict(row)
    for key, value in d.items():
        if isinstance(value, datetime):
            d[key] = value.isoformat()
        elif isinstance(value, uuid.UUID):
            d[key] = str(value)
        # Parse JSONB fields back to Python dicts
        elif isinstance(value, str) and key in ("rubric",):
            try:
                d[key] = json.loads(value)
            except (json.JSONDecodeError, TypeError):
                pass
    return d
