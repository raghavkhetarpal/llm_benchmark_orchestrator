"""
db/redis_client.py — Redis client for WebSocket metrics cache and health checks.

Job queuing is handled exclusively by scheduler/redis_streams.py (durable)
or scheduler/heap_queue.py (explicit memory test/dev adapter).
"""

import json
import os
from typing import Optional

import redis.asyncio as aioredis


_client: Optional[aioredis.Redis] = None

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


async def set_metrics_snapshot(data: dict) -> None:
    """Store a metrics snapshot as a JSON string in Redis with a TTL."""
    client = await get_client()
    serialized = json.dumps(data, default=str)
    await client.set(METRICS_SNAPSHOT_KEY, serialized, ex=METRICS_TTL_S)


async def get_metrics_snapshot() -> Optional[dict]:
    """Read and parse the current metrics snapshot from Redis."""
    client = await get_client()
    raw = await client.get(METRICS_SNAPSHOT_KEY)
    if raw is None:
        return None
    return json.loads(raw)


async def ping() -> bool:
    """Return True if Redis responds to PING, False otherwise."""
    try:
        client = await get_client()
        return bool(await client.ping())
    except Exception:
        return False
