"""
db/redis_client.py — Redis client for job queue operations and WebSocket cache.

Uses redis.asyncio (the modern async Redis client, formerly aioredis).
All JSON parsing uses json.loads() — no regex.
"""

import json
import os
from typing import Any, Optional

import redis.asyncio as aioredis


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

_client: Optional[aioredis.Redis] = None

# Redis key constants
QUEUE_KEY = "orchestrator:job_queue"
METRICS_SNAPSHOT_KEY = "orchestrator:metrics_snapshot"
METRICS_TTL_S = 5


async def get_client() -> aioredis.Redis:
    """Get or create the global async Redis client."""
    global _client
    if _client is not None:
        return _client

    url = os.getenv("REDIS_URL", "redis://localhost:6379")
    _client = aioredis.from_url(
        url,
        encoding="utf-8",
        decode_responses=True,
    )
    return _client


async def close_client() -> None:
    """Gracefully close the Redis connection."""
    global _client
    if _client is not None:
        await _client.close()
        _client = None


# ---------------------------------------------------------------------------
# Job Queue Operations (Redis Sorted Set)
# ---------------------------------------------------------------------------

async def push_job_to_queue(job_id: str, priority: float) -> None:
    """
    Add a job to the priority queue using ZADD on a sorted set.

    The score is the priority value — lower score = higher priority,
    matching the min-heap semantics of the scheduler.
    """
    client = await get_client()
    await client.zadd(QUEUE_KEY, {job_id: priority})


async def pop_job_from_queue() -> Optional[str]:
    """
    Pop the highest-priority (lowest-score) job from the queue using ZPOPMIN.

    Returns the job_id string, or None if the queue is empty.
    """
    client = await get_client()
    result = await client.zpopmin(QUEUE_KEY, count=1)
    if not result:
        return None
    # zpopmin returns list of (member, score) tuples
    job_id, _score = result[0]
    return job_id


async def get_queue_depth() -> int:
    """Return the current number of jobs in the queue."""
    client = await get_client()
    return await client.zcard(QUEUE_KEY)


# ---------------------------------------------------------------------------
# WebSocket Metrics Cache
# ---------------------------------------------------------------------------

async def set_metrics_snapshot(data: dict) -> None:
    """
    Store a metrics snapshot as a JSON string in Redis with a TTL.

    The dashboard WebSocket handler reads from this key — O(1) — rather
    than querying PostgreSQL on every push, decoupling read load from
    the write path.
    """
    client = await get_client()
    serialized = json.dumps(data, default=str)
    await client.set(METRICS_SNAPSHOT_KEY, serialized, ex=METRICS_TTL_S)


async def get_metrics_snapshot() -> Optional[dict]:
    """
    Read and parse the current metrics snapshot from Redis.

    Returns the parsed dict, or None if no snapshot exists (expired or unset).
    Uses json.loads() for parsing — no regex.
    """
    client = await get_client()
    raw = await client.get(METRICS_SNAPSHOT_KEY)
    if raw is None:
        return None
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

async def ping() -> bool:
    """Ping Redis to verify connectivity."""
    try:
        client = await get_client()
        return await client.ping()
    except Exception:
        return False
