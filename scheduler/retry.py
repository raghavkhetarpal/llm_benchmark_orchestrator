"""
scheduler/retry.py — ExponentialBackoff with jitter and DeadLetterQueue.

Consumes MAX_RETRIES and RETRY_BASE_DELAY_S from environment variables,
supports Retry-After header hints, and optionally mirrors DLQ entries to Redis.
"""

import asyncio
import json
import os
import random
from typing import Optional

import structlog

logger = structlog.get_logger(__name__)

DLQ_REDIS_KEY = "orchestrator:dlq"


class ExponentialBackoff:
    """Computes jittered exponential retry delays: base^attempt * jitter."""

    def __init__(
        self,
        base: Optional[int] = None,
        max_retries: Optional[int] = None,
        max_delay_s: float = 60.0,
    ) -> None:
        self.base = base if base is not None else int(os.getenv("RETRY_BASE_DELAY_S", "2"))
        self.max_retries = (
            max_retries if max_retries is not None else int(os.getenv("MAX_RETRIES", "3"))
        )
        self.max_delay_s = max_delay_s

    def next_delay(self, attempt: int, retry_after_s: Optional[float] = None) -> float:
        base_delay = float(self.base ** attempt)
        jittered = base_delay * random.uniform(0.75, 1.25)
        if retry_after_s is not None and retry_after_s > 0:
            jittered = max(jittered, float(retry_after_s))
        return min(jittered, self.max_delay_s)

    def should_retry(self, retry_count: int) -> bool:
        return retry_count < self.max_retries


class DeadLetterQueue:
    """Async-safe Dead Letter Queue with optional Redis persistence."""

    def __init__(self) -> None:
        self._items: list[dict] = []
        self._lock: Optional[asyncio.Lock] = None

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def push(self, job: dict, error: str) -> None:
        entry = {
            "job_id": job.get("job_id", ""),
            "model": (job.get("models") or ["unknown"])[0] if len(job.get("models") or []) == 1 else job.get("models"),
            "job": job,
            "error": error,
        }
        async with self._get_lock():
            self._items.append(entry)
        try:
            from db import redis_client
            client = await redis_client.get_client()
            await client.lpush(DLQ_REDIS_KEY, json.dumps(entry, default=str))
            await client.ltrim(DLQ_REDIS_KEY, 0, 199)
        except Exception:
            pass
        logger.warning(
            "dlq_push",
            job_id=job.get("job_id"),
            error=error,
            dlq_size=len(self._items),
        )

    async def list_items(self, limit: int = 50) -> list[dict]:
        async with self._get_lock():
            if self._items:
                return list(reversed(self._items[-limit:]))
        try:
            from db import redis_client
            client = await redis_client.get_client()
            raw = await client.lrange(DLQ_REDIS_KEY, 0, limit - 1)
            return [json.loads(x) for x in raw]
        except Exception:
            return []

    async def drain(self) -> list[dict]:
        async with self._get_lock():
            items = list(self._items)
            self._items.clear()
        try:
            from db import redis_client
            client = await redis_client.get_client()
            await client.delete(DLQ_REDIS_KEY)
        except Exception:
            pass
        return items

    def size(self) -> int:
        return len(self._items)
