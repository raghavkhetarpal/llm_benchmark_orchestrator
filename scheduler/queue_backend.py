"""
scheduler/queue_backend.py — Single authoritative queue enqueue boundary.

Resolves queue-path ambiguity:
- JOB_QUEUE_BACKEND=redis_streams (default): enqueues 1 durable Redis Stream
  message per (job_id, model) unit of work. Fails loudly (HTTP 503) if Redis
  is unavailable rather than silently falling back to in-memory state.
- JOB_QUEUE_BACKEND=memory: explicit in-process HeapPriorityQueue adapter for
  unit tests and local no-Redis runs.
"""

import copy
import os
from typing import Any

from fastapi import HTTPException

from db import postgres
from scheduler import redis_streams
from scheduler.dispatcher import emit_lifecycle_event


def get_queue_backend() -> str:
    backend = os.getenv("JOB_QUEUE_BACKEND", "redis_streams").strip().lower()
    if backend not in ("redis_streams", "memory"):
        raise ValueError(f"Unsupported JOB_QUEUE_BACKEND: {backend!r}")
    return backend


async def enqueue_job_units(heap_queue: Any, job_dict: dict[str, Any]) -> None:
    """
    Enqueue one unit-of-work message per target model so Redis Streams
    XACK/XAUTOCLAIM granularity matches PostgreSQL UNIQUE (job_id, model).
    """
    backend = get_queue_backend()
    models = list(job_dict.get("models") or [])
    if not models:
        return

    original_models = list(job_dict.get("original_models") or models)

    if backend == "redis_streams":
        try:
            units: list[dict[str, Any]] = []
            for model in models:
                unit = copy.deepcopy(job_dict)
                unit["models"] = [model]
                unit["original_models"] = original_models
                units.append(unit)
            await redis_streams.enqueue_units_atomic(str(job_dict["job_id"]), units)
            await emit_lifecycle_event(
                "Queued",
                str(job_dict["job_id"]),
                detail=f"Redis Streams ({len(models)} unit(s))",
            )
            return
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Durable queue (redis_streams) unavailable: {exc}",
            ) from exc

    # Explicit memory backend
    for model in models:
        unit = copy.deepcopy(job_dict)
        unit["models"] = [model]
        unit["original_models"] = original_models
        heap_queue.push(unit, unit.get("priority", 5))
    await emit_lifecycle_event(
        "Queued",
        str(job_dict["job_id"]),
        detail=f"HeapPriorityQueue ({len(models)} unit(s))",
    )


async def relay_pending_outbox(heap_queue: Any = None, limit: int = 20) -> int:
    """
    Relay pending transactional outbox entries into the active queue backend.
    Idempotent: enqueue_units_atomic deduplicates jobs that Redis already accepted
    before an ambiguous API timeout.
    """
    pending = await postgres.get_pending_outbox(limit=limit)
    relayed = 0
    for row in pending:
        jid = row["job_id"]
        payload = row["payload"]
        try:
            await enqueue_job_units(heap_queue, payload)
            await postgres.mark_outbox_dispatched(jid)
            relayed += 1
        except Exception as exc:
            await postgres.record_outbox_error(jid, str(exc))
    return relayed
