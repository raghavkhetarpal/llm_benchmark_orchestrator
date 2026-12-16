"""
scheduler/quota_manager.py — Per-provider and per-model quota & rate-limit tracker.

Tracks RPM, TPM, and daily RPD budgets to prevent free-tier bursts from
immediately exhausting provider quotas. Supports optional Redis-backed daily
counters with graceful in-memory fallback.
"""

from collections import defaultdict, deque
import time
from typing import Any, Optional

from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY


class QuotaManager:
    """Tracks sliding-window RPM/TPM, daily RPD, and active cooldowns."""

    def __init__(self) -> None:
        self._rpm_windows: dict[str, deque[float]] = defaultdict(deque)
        self._tpm_windows: dict[str, deque[tuple[float, int]]] = defaultdict(deque)
        self._daily_counts: dict[str, int] = defaultdict(int)
        self._daily_day: str = time.strftime("%Y-%m-%d", time.gmtime())
        self._cooldowns: dict[str, float] = {}
        self._exhausted: dict[str, str] = {}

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
            return False, f"daily_quota_exhausted:{self._exhausted[provider]}"

        cooldown_until = self._cooldowns.get(provider, 0.0)
        if now < cooldown_until:
            return False, f"cooldown_{round(cooldown_until - now, 1)}s"

        self._prune_minute(provider, now)
        rpm_cap = prov_spec.rpm_limit if prov_spec else spec.rpm_limit
        if len(self._rpm_windows[provider]) >= rpm_cap:
            return False, "rpm_limit"

        if prov_spec and prov_spec.tpm_limit:
            used_tpm = sum(tok for _, tok in self._tpm_windows[provider])
            if used_tpm >= int(prov_spec.tpm_limit * 0.90):
                return False, "tpm_limit"

        if prov_spec and prov_spec.rpd_limit:
            if self._daily_counts[provider] >= prov_spec.rpd_limit:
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
                "status": (
                    "exhausted"
                    if provider in self._exhausted
                    else ("rate_limited" if cooldown_rem > 0 else "healthy")
                ),
            }
        return snapshot


quota_manager = QuotaManager()
