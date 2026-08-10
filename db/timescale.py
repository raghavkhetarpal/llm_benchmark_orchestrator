"""
db/timescale.py — TimescaleDB hypertable operations for latency time-series.

TimescaleDB runs as a PostgreSQL extension inside the
timescale/timescaledb:latest-pg15 Docker image. The hypertable is created
by db/migrations/001_initial.sql (which runs CREATE EXTENSION IF NOT EXISTS
timescaledb before any hypertable DDL).

This module provides insert and query functions for the latency_series
hypertable. It reuses the asyncpg pool from db/postgres.py.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional

from db.postgres import get_pool


# ---------------------------------------------------------------------------
# Insert
# ---------------------------------------------------------------------------

async def insert_latency(
    job_id: uuid.UUID,
    model: str,
    latency_ms: int,
    ts: Optional[datetime] = None,
) -> None:
    """
    Insert a latency data point into the latency_series hypertable.

    Args:
        job_id: The benchmark job UUID.
        model: Model identifier (e.g. 'gpt-4o', 'llama3-70b-8192').
        latency_ms: Wall-clock latency in milliseconds.
        ts: Timestamp for the data point. Defaults to NOW() if not provided.
    """
    pool = await get_pool()

    if ts is None:
        ts = datetime.now(timezone.utc)

    await pool.execute(
        """
        INSERT INTO latency_series (ts, job_id, model, latency_ms)
        VALUES ($1, $2, $3, $4)
        """,
        ts,
        job_id,
        model,
        latency_ms,
    )


# ---------------------------------------------------------------------------
# Query
# ---------------------------------------------------------------------------

async def query_p50_p99(
    model: Optional[str] = None,
    window: str = "1h",
) -> dict[str, dict]:
    """
    Query p50 and p99 latency from the latency_series hypertable.

    Uses percentile_cont() which is efficient on TimescaleDB hypertables
    due to their chunk-based storage and automatic time partitioning.

    Args:
        model: Optional model filter. If None, returns stats for all models.
        window: Time window string — '15m', '1h', '6h', '24h'.

    Returns:
        Dict keyed by model name, each containing:
        {p50_ms: int, p99_ms: int, sample_count: int}
    """
    pool = await get_pool()

    interval_map = {
        "15m": "15 minutes",
        "1h": "1 hour",
        "6h": "6 hours",
        "24h": "24 hours",
    }
    interval = interval_map.get(window, "1 hour")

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
