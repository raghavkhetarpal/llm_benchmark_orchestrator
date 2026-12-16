"""
scheduler/redis_streams.py — Durable priority-laned Redis Streams job queue.

Provides at-least-once delivery across independent worker processes using:
- 3 priority lanes: high (1-3), normal (4-7), low (8-10)
- Consumer groups (XGROUP / XREADGROUP / XACK)
- Visibility-timeout recovery via XAUTOCLAIM for crashed workers
- Atomic ownership-verified XACK (Lua XPENDING owner check + XACK) to prevent
  stale consumers from acknowledging messages reclaimed by another consumer
- Atomic multi-unit enqueue (Lua EXISTS + N * XADD + SET) to prevent partial
  logical-job enqueue and duplicate enqueues on retry
- Namespace isolation via REDIS_STREAM_PREFIX for safe testing
"""

import json
import os
import socket
from typing import Any, Optional

import structlog

from db import redis_client

logger = structlog.get_logger(__name__)

DEFAULT_STREAM_PREFIX = "orchestrator:stream"
STREAM_HIGH = f"{DEFAULT_STREAM_PREFIX}:high"
STREAM_NORMAL = f"{DEFAULT_STREAM_PREFIX}:normal"
STREAM_LOW = f"{DEFAULT_STREAM_PREFIX}:low"
ALL_STREAMS = (STREAM_HIGH, STREAM_NORMAL, STREAM_LOW)
GROUP_NAME = "orchestrator_workers"

# Lua script: Atomically verify consumer owns the PEL entry before XACK.
# Returns 1 if acknowledged by owner, 0 if not in PEL or owned by another consumer.
_LUA_ACK_IF_OWNER = """
local pending = redis.call("XPENDING", KEYS[1], ARGV[1], ARGV[2], ARGV[2], 1)
if pending and #pending > 0 then
    local owner = pending[1][2]
    if owner == ARGV[3] then
        redis.call("XACK", KEYS[1], ARGV[1], ARGV[2])
        return 1
    end
    return 0
end
return 0
"""

# Lua script: Atomically enqueue all (stream, payload) units for a logical job
# iff the dedup key does not already exist. Prevents partial enqueue and
# makes retries for the same job_id idempotent.
_LUA_ENQUEUE_UNITS_ATOMIC = """
if redis.call("EXISTS", KEYS[1]) == 1 then
    return {"ALREADY_ENQUEUED"}
end
local ttl = tonumber(ARGV[1])
local count = tonumber(ARGV[2])
local ids = {}
local idx = 3
for i = 1, count do
    local stream = ARGV[idx]
    local payload = ARGV[idx + 1]
    local msg_id = redis.call("XADD", stream, "*", "payload", payload)
    table.insert(ids, msg_id)
    idx = idx + 2
end
redis.call("SET", KEYS[1], "1", "EX", ttl)
return ids
"""


def get_stream_prefix() -> str:
    return os.getenv("REDIS_STREAM_PREFIX", DEFAULT_STREAM_PREFIX).strip() or DEFAULT_STREAM_PREFIX


def get_streams() -> tuple[str, str, str]:
    prefix = get_stream_prefix()
    return (f"{prefix}:high", f"{prefix}:normal", f"{prefix}:low")


def stream_for_priority(priority: int) -> str:
    s_high, s_normal, s_low = get_streams()
    if priority <= 3:
        return s_high
    if priority <= 7:
        return s_normal
    return s_low


def default_consumer_name() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


async def ensure_groups() -> None:
    client = await redis_client.get_client()
    for stream in get_streams():
        try:
            await client.xgroup_create(stream, GROUP_NAME, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                logger.warning("xgroup_create_error", stream=stream, error=str(exc))


async def enqueue_job(job: dict[str, Any]) -> str:
    client = await redis_client.get_client()
    priority = int(job.get("priority", 5))
    stream = stream_for_priority(priority)
    msg_id = await client.xadd(stream, {"payload": json.dumps(job, default=str)})
    return str(msg_id)


async def enqueue_units_atomic(
    job_id: str,
    units: list[dict[str, Any]],
    dedup_ttl_s: int = 86400,
) -> dict[str, Any]:
    """
    Atomically enqueue all unit-of-work messages for a logical job_id via Lua.
    Returns {"enqueued": bool, "deduplicated": bool, "message_ids": list[str]}.
    """
    if not units:
        return {"enqueued": False, "deduplicated": False, "message_ids": []}

    client = await redis_client.get_client()
    prefix = get_stream_prefix()
    dedup_key = f"{prefix}:enqueued:{job_id}"

    args: list[Any] = [str(dedup_ttl_s), str(len(units))]
    for unit in units:
        priority = int(unit.get("priority", 5))
        args.append(stream_for_priority(priority))
        args.append(json.dumps(unit, default=str))

    res = await client.eval(_LUA_ENQUEUE_UNITS_ATOMIC, 1, dedup_key, *args)
    if res and len(res) == 1 and res[0] == "ALREADY_ENQUEUED":
        return {"enqueued": False, "deduplicated": True, "message_ids": []}
    return {"enqueued": True, "deduplicated": False, "message_ids": [str(x) for x in (res or [])]}


async def read_next_job(
    consumer: str,
    block_ms: int = 500,
) -> Optional[tuple[str, str, dict[str, Any]]]:
    """
    Read next job strictly in priority order: high -> normal -> low.
    Returns (stream_name, message_id, job_dict) or None.
    """
    client = await redis_client.get_client()
    streams = get_streams()
    s_low = streams[2]
    for stream in streams:
        resp = await client.xreadgroup(
            groupname=GROUP_NAME,
            consumername=consumer,
            streams={stream: ">"},
            count=1,
            block=block_ms if stream == s_low else 10,
        )
        if resp:
            _stream_name, messages = resp[0]
            if messages:
                msg_id, fields = messages[0]
                payload = json.loads(fields["payload"])
                return stream, str(msg_id), payload
    return None


async def ack_job(stream: str, message_id: str) -> None:
    client = await redis_client.get_client()
    await client.xack(stream, GROUP_NAME, message_id)


async def ack_if_owner(stream: str, message_id: str, consumer: str) -> bool:
    """
    Atomically verify that `consumer` still owns `message_id` in the PEL
    before calling XACK. Prevents a stale worker from acknowledging a message
    that has already been reclaimed by another worker via XAUTOCLAIM.
    """
    client = await redis_client.get_client()
    res = await client.eval(_LUA_ACK_IF_OWNER, 1, stream, GROUP_NAME, message_id, consumer)
    acked = bool(int(res or 0))
    if not acked:
        logger.warning(
            "stale_consumer_ack_fenced",
            stream=stream,
            message_id=message_id,
            consumer=consumer,
        )
    return acked


async def reclaim_stale_jobs(
    consumer: str,
    min_idle_ms: Optional[int] = None,
    count: int = 5,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Use XAUTOCLAIM to recover pending jobs from crashed/stalled workers."""
    if min_idle_ms is None:
        min_idle_ms = int(os.getenv("VISIBILITY_TIMEOUT_MS", "60000"))
    client = await redis_client.get_client()
    reclaimed: list[tuple[str, str, dict[str, Any]]] = []
    for stream in get_streams():
        try:
            res = await client.xautoclaim(
                name=stream,
                groupname=GROUP_NAME,
                consumername=consumer,
                min_idle_time=min_idle_ms,
                start_id="0-0",
                count=count,
            )
            messages = res[1] if len(res) > 1 else []
            for msg_id, fields in messages:
                if fields and "payload" in fields:
                    reclaimed.append((stream, str(msg_id), json.loads(fields["payload"])))
        except Exception:
            pass
    return reclaimed


async def _incr_metric(kind: str, job_id: str, model: str) -> int:
    try:
        client = await redis_client.get_client()
        prefix = get_stream_prefix()
        key = f"{prefix}:{kind}:{job_id}"
        val = await client.hincrby(key, model, 1)
        await client.expire(key, 86400)
        return int(val)
    except Exception:
        return 0


async def _get_metric(kind: str, job_id: str, model: Optional[str] = None) -> dict[str, int] | int:
    try:
        client = await redis_client.get_client()
        prefix = get_stream_prefix()
        key = f"{prefix}:{kind}:{job_id}"
        if model is not None:
            val = await client.hget(key, model)
            return int(val) if val is not None else 0
        raw = await client.hgetall(key)
        return {k: int(v) for k, v in raw.items()}
    except Exception:
        return 0 if model is not None else {}


async def increment_provider_attempt(job_id: str, model: str) -> int:
    return await _incr_metric("provider_attempts", job_id, model)


async def get_provider_attempts(job_id: str, model: Optional[str] = None) -> dict[str, int] | int:
    return await _get_metric("provider_attempts", job_id, model)


async def increment_provider_call_started(job_id: str, model: str) -> int:
    return await _incr_metric("provider_calls_started", job_id, model)


async def get_provider_calls_started(job_id: str, model: Optional[str] = None) -> dict[str, int] | int:
    return await _get_metric("provider_calls_started", job_id, model)


async def increment_provider_response_returned(job_id: str, model: str) -> int:
    return await _incr_metric("provider_responses_returned", job_id, model)


async def get_provider_responses_returned(job_id: str, model: Optional[str] = None) -> dict[str, int] | int:
    return await _get_metric("provider_responses_returned", job_id, model)


async def stream_depth_stats() -> dict[str, Any]:
    """Return pending + queued counts per priority stream."""
    try:
        client = await redis_client.get_client()
        s_high, s_normal, s_low = get_streams()
        high = await client.xlen(s_high)
        normal = await client.xlen(s_normal)
        low = await client.xlen(s_low)
        pending = 0
        for stream in (s_high, s_normal, s_low):
            try:
                p = await client.xpending(stream, GROUP_NAME)
                if isinstance(p, dict):
                    pending += int(p.get("pending", 0))
            except Exception:
                pass
        return {
            "high": int(high),
            "normal": int(normal),
            "low": int(low),
            "pending": pending,
            "total": int(high + normal + low),
        }
    except Exception:
        return {"high": 0, "normal": 0, "low": 0, "pending": 0, "total": 0}
