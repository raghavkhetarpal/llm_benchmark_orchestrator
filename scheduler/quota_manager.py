"""
scheduler/quota_manager.py — Shared Redis-backed + in-memory quota & rate-limit manager.

Tracks sliding-window RPM/TPM, daily RPD, active provider cooldowns (Retry-After),
and global throttle counts atomically across worker processes using Redis Lua,
with automatic in-memory fallback for unit tests without Redis.
"""

from collections import defaultdict, deque
import os
import random
import time
from typing import Any, Optional

from db import redis_client
from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY

# Atomic Lua script for multi-worker quota check + reservation:
# KEYS: [cooldown_key, exhausted_key, rpm_zset, tpm_zset, rpd_key, throttle_key]
# ARGV: [now_ms, window_ms, rpm_cap, tpm_cap_90pct, rpd_cap, est_tokens, member_id]
# Returns: {"ok", rpm_used, tpm_used, rpd_used} or {"rejected", reason}
_LUA_TRY_ACQUIRE = """
if redis.call("EXISTS", KEYS[2]) == 1 then
    redis.call("INCR", KEYS[6])
    return {"rejected", "daily_quota_exhausted:Upstream daily quota exhausted"}
end
local pttl = redis.call("PTTL", KEYS[1])
if pttl > 0 then
    redis.call("INCR", KEYS[6])
    return {"rejected", "cooldown_" .. string.format("%.1f", pttl / 1000.0) .. "s"}
end

local now_ms = tonumber(ARGV[1])
local cutoff = now_ms - tonumber(ARGV[2])
local rpm_cap = tonumber(ARGV[3])
local tpm_cap = tonumber(ARGV[4])
local rpd_cap = tonumber(ARGV[5])
local est_tokens = tonumber(ARGV[6])
local member_id = ARGV[7]

redis.call("ZREMRANGEBYSCORE", KEYS[3], "-inf", cutoff)
local rpm_used = redis.call("ZCARD", KEYS[3])
if rpm_cap > 0 and rpm_used >= rpm_cap then
    redis.call("INCR", KEYS[6])
    return {"rejected", "rpm_limit"}
end

redis.call("ZREMRANGEBYSCORE", KEYS[4], "-inf", cutoff)
local tpm_used = 0
if tpm_cap > 0 then
    local members = redis.call("ZRANGE", KEYS[4], 0, -1)
    for _, m in ipairs(members) do
        local tok = tonumber(string.match(m, ":(%d+)$") or "0")
        tpm_used = tpm_used + tok
    end
    if tpm_used + est_tokens > tpm_cap then
        redis.call("INCR", KEYS[6])
        return {"rejected", "tpm_limit"}
    end
end

local rpd_used = tonumber(redis.call("GET", KEYS[5]) or "0")
if rpd_cap > 0 and rpd_used >= rpd_cap then
    redis.call("INCR", KEYS[6])
    return {"rejected", "rpd_limit"}
end

redis.call("ZADD", KEYS[3], now_ms, member_id)
redis.call("PEXPIRE", KEYS[3], 65000)
redis.call("ZADD", KEYS[4], now_ms, member_id .. ":" .. tostring(est_tokens))
redis.call("PEXPIRE", KEYS[4], 65000)
local new_rpd = redis.call("INCR", KEYS[5])
if new_rpd == 1 then
    redis.call("EXPIRE", KEYS[5], 86400)
end
return {"ok", tostring(rpm_used + 1), tostring(tpm_used + est_tokens), tostring(new_rpd)}
"""


def estimate_token_reservation(prompt: str, max_tokens: int) -> int:
    """Return the conservative TPM reservation used before provider dispatch.

    This character-count heuristic is not tokenizer output. Benchmarks should
    call this helper so the reported reservation matches the scheduler.
    """
    return max(64, len(str(prompt)) // 4 + int(max_tokens or 1024))


def _quota_prefix() -> str:
    base = os.getenv("REDIS_STREAM_PREFIX", "orchestrator:stream").strip() or "orchestrator:stream"
    return f"{base}:quota"


class QuotaManager:
    """Tracks sliding-window RPM/TPM, daily RPD, cooldowns, and throttle counts."""

    def __init__(self) -> None:
        self._rpm_windows: dict[str, deque[float]] = defaultdict(deque)
        self._tpm_windows: dict[str, deque[tuple[float, int]]] = defaultdict(deque)
        self._daily_counts: dict[str, int] = defaultdict(int)
        self._daily_day: str = time.strftime("%Y-%m-%d", time.gmtime())
        self._cooldowns: dict[str, float] = {}
        self._exhausted: dict[str, str] = {}
        self._throttles: dict[str, int] = defaultdict(int)

    def _roll_day_if_needed(self) -> None:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if today != self._daily_day:
            self._daily_day = today
            self._daily_counts.clear()
            self._exhausted.clear()

    def _prune_minute(self, provider: str, now: float) -> None:
        cutoff = now - 60.0
        rq = self._rpm_windows[provider]
        while rq and rq[0] < cutoff:
            rq.popleft()
        tq = self._tpm_windows[provider]
        while tq and tq[0][0] < cutoff:
            tq.popleft()

    def _provider_keys(self, provider: str) -> list[str]:
        pfx = _quota_prefix()
        day = time.strftime("%Y-%m-%d", time.gmtime())
        return [
            f"{pfx}:{provider}:cooldown",
            f"{pfx}:{provider}:exhausted:{day}",
            f"{pfx}:{provider}:rpm",
            f"{pfx}:{provider}:tpm",
            f"{pfx}:{provider}:rpd:{day}",
            f"{pfx}:{provider}:throttles",
        ]

    # ------------------------------------------------------------------
    # Synchronous in-memory API (unit-test compatible + fallback)
    # ------------------------------------------------------------------

    def can_dispatch(self, model_id: str) -> tuple[bool, Optional[str]]:
        """Check whether model_id's provider has remaining RPM/TPM/RPD budget."""
        self._roll_day_if_needed()
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return False, "unknown_model"

        provider = spec.provider
        prov_spec = PROVIDER_REGISTRY.get(provider)
        now = time.monotonic()

        if provider in self._exhausted:
            self._throttles[provider] += 1
            return False, f"daily_quota_exhausted:{self._exhausted[provider]}"

        cooldown_until = self._cooldowns.get(provider, 0.0)
        if now < cooldown_until:
            self._throttles[provider] += 1
            return False, f"cooldown_{round(cooldown_until - now, 1)}s"

        self._prune_minute(provider, now)
        rpm_cap = prov_spec.rpm_limit if prov_spec else spec.rpm_limit
        if len(self._rpm_windows[provider]) >= rpm_cap:
            self._throttles[provider] += 1
            return False, "rpm_limit"

        if prov_spec and prov_spec.tpm_limit:
            used_tpm = sum(tok for _, tok in self._tpm_windows[provider])
            if used_tpm >= int(prov_spec.tpm_limit * 0.90):
                self._throttles[provider] += 1
                return False, "tpm_limit"

        if prov_spec and prov_spec.rpd_limit:
            if self._daily_counts[provider] >= prov_spec.rpd_limit:
                self._throttles[provider] += 1
                return False, "rpd_limit"

        return True, None

    def record_dispatch(self, model_id: str, estimated_tokens: int = 200) -> None:
        self._roll_day_if_needed()
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return
        now = time.monotonic()
        self._rpm_windows[spec.provider].append(now)
        self._tpm_windows[spec.provider].append((now, estimated_tokens))
        self._daily_counts[spec.provider] += 1

    def record_usage(self, model_id: str, actual_tokens: Optional[int]) -> None:
        if not actual_tokens:
            return
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return
        self._tpm_windows[spec.provider].append((time.monotonic(), max(0, actual_tokens - 200)))

    def record_rate_limit(
        self,
        model_id: str,
        retry_after_s: Optional[float] = None,
        is_daily: bool = False,
    ) -> None:
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return
        if is_daily:
            self._exhausted[spec.provider] = "Upstream daily quota exhausted"
        else:
            delay = min(max(retry_after_s or 5.0, 1.0), 60.0)
            self._cooldowns[spec.provider] = time.monotonic() + delay

    # ------------------------------------------------------------------
    # Shared Redis-backed atomic API (multi-worker safe)
    # ------------------------------------------------------------------

    async def try_acquire_async(
        self,
        model_id: str,
        estimated_tokens: int = 200,
    ) -> tuple[bool, Optional[str]]:
        """Atomically check and reserve RPM/TPM/RPD budget across all workers via Redis Lua."""
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return False, "unknown_model"

        provider = spec.provider
        prov_spec = PROVIDER_REGISTRY.get(provider)
        rpm_cap = prov_spec.rpm_limit if prov_spec else spec.rpm_limit
        tpm_cap_90 = int(prov_spec.tpm_limit * 0.90) if (prov_spec and prov_spec.tpm_limit) else 0
        rpd_cap = int(prov_spec.rpd_limit) if (prov_spec and prov_spec.rpd_limit) else 0

        try:
            client = await redis_client.get_client()
            keys = self._provider_keys(provider)
            now_ms = int(time.time() * 1000)
            member_id = f"{now_ms}:{os.getpid()}:{random.randint(1000, 999999)}"
            res = await client.eval(
                _LUA_TRY_ACQUIRE,
                len(keys),
                *keys,
                str(now_ms),
                "60000",
                str(rpm_cap),
                str(tpm_cap_90),
                str(rpd_cap),
                str(estimated_tokens),
                member_id,
            )
            if res and res[0] == "ok":
                self.record_dispatch(model_id, estimated_tokens=estimated_tokens)
                return True, None
            reason = str(res[1]) if res and len(res) > 1 else "quota_rejected"
            self._throttles[provider] += 1
            return False, reason
        except Exception:
            backend = os.getenv("JOB_QUEUE_BACKEND", "redis_streams").strip().lower()
            if backend == "redis_streams":
                # Fail closed in distributed mode: never fall back to per-process
                # counters that would let multiple workers exceed shared limits.
                self._throttles[provider] += 1
                return False, "quota_backend_unavailable"
            # Single-process memory mode fallback
            ok, reason = self.can_dispatch(model_id)
            if ok:
                self.record_dispatch(model_id, estimated_tokens=estimated_tokens)
            return ok, reason

    async def record_usage_async(self, model_id: str, actual_tokens: Optional[int], estimated_tokens: int = 200) -> None:
        self.record_usage(model_id, actual_tokens)
        delta = max(0, (actual_tokens or 0) - estimated_tokens)
        if delta <= 0:
            return
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return
        try:
            client = await redis_client.get_client()
            keys = self._provider_keys(spec.provider)
            now_ms = int(time.time() * 1000)
            member_id = f"{now_ms}:{os.getpid()}:{random.randint(1000, 999999)}:{delta}"
            await client.zadd(keys[3], {member_id: now_ms})
            await client.pexpire(keys[3], 65000)
        except Exception:
            pass

    async def record_rate_limit_async(
        self,
        model_id: str,
        retry_after_s: Optional[float] = None,
        is_daily: bool = False,
    ) -> None:
        self.record_rate_limit(model_id, retry_after_s=retry_after_s, is_daily=is_daily)
        spec = MODEL_REGISTRY.get(model_id)
        if spec is None:
            return
        try:
            client = await redis_client.get_client()
            keys = self._provider_keys(spec.provider)
            if is_daily:
                await client.set(keys[1], "1", ex=86400)
            else:
                delay_ms = int(min(max(retry_after_s or 5.0, 1.0), 60.0) * 1000)
                await client.set(keys[0], "1", px=delay_ms)
        except Exception:
            pass

    async def status_snapshot_async(self) -> dict[str, Any]:
        """Return global Redis-backed quota snapshot across all worker processes."""
        try:
            client = await redis_client.get_client()
            now_ms = int(time.time() * 1000)
            cutoff = now_ms - 60000
            snapshot: dict[str, Any] = {}
            for provider, prov_spec in PROVIDER_REGISTRY.items():
                keys = self._provider_keys(provider)
                await client.zremrangebyscore(keys[2], "-inf", cutoff)
                await client.zremrangebyscore(keys[3], "-inf", cutoff)
                rpm_used = int(await client.zcard(keys[2]))
                tpm_members = await client.zrange(keys[3], 0, -1)
                used_tpm = sum(int(str(m).rsplit(":", 1)[-1]) for m in tpm_members if ":" in str(m))
                rpd_used = int(await client.get(keys[4]) or 0)
                pttl = int(await client.pttl(keys[0]))
                cooldown_rem = max(0.0, round(pttl / 1000.0, 1)) if pttl > 0 else 0.0
                exhausted = bool(await client.exists(keys[1]))
                throttles = int(await client.get(keys[5]) or 0)
                snapshot[provider] = {
                    "rpm_used": rpm_used,
                    "rpm_limit": prov_spec.rpm_limit,
                    "tpm_used": used_tpm,
                    "tpm_limit": prov_spec.tpm_limit,
                    "rpd_used": rpd_used,
                    "rpd_limit": prov_spec.rpd_limit,
                    "cooldown_remaining_s": cooldown_rem,
                    "exhausted": exhausted,
                    "throttles": throttles,
                    "status": (
                        "exhausted"
                        if exhausted
                        else ("rate_limited" if cooldown_rem > 0 else "healthy")
                    ),
                }
            return snapshot
        except Exception:
            return self.status_snapshot()

    def status_snapshot(self) -> dict[str, Any]:
        self._roll_day_if_needed()
        now = time.monotonic()
        snapshot: dict[str, Any] = {}
        for provider, prov_spec in PROVIDER_REGISTRY.items():
            self._prune_minute(provider, now)
            cooldown_rem = max(0.0, round(self._cooldowns.get(provider, 0.0) - now, 1))
            used_tpm = sum(tok for _, tok in self._tpm_windows[provider])
            snapshot[provider] = {
                "rpm_used": len(self._rpm_windows[provider]),
                "rpm_limit": prov_spec.rpm_limit,
                "tpm_used": used_tpm,
                "tpm_limit": prov_spec.tpm_limit,
                "rpd_used": self._daily_counts[provider],
                "rpd_limit": prov_spec.rpd_limit,
                "cooldown_remaining_s": cooldown_rem,
                "exhausted": provider in self._exhausted,
                "throttles": self._throttles.get(provider, 0),
                "status": (
                    "exhausted"
                    if provider in self._exhausted
                    else ("rate_limited" if cooldown_rem > 0 else "healthy")
                ),
            }
        return snapshot


quota_manager = QuotaManager()
