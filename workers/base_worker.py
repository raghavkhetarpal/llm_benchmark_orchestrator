"""
workers/base_worker.py — Abstract BaseWorker, WorkerError, and error classification.

BaseWorker is the ABC for all LLM provider workers. Concrete workers
(GroqWorker, OpenAIWorker, GeminiWorker, OpenRouterWorker) implement run().

WorkerError is the only exception that should escape any worker, carrying
structured retryability metadata (is_retryable, status_code, retry_after_s,
error_kind) so the dispatcher never retries permanent failures (e.g. 401/404/402).
"""

import asyncio
import os
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Coroutine, Optional

from workers.metrics import JobMetrics


class WorkerError(Exception):
    """
    Uniform error contract raised by all concrete workers.

    Attributes:
        model: Model identifier that failed.
        job_id: Job UUID string.
        is_retryable: Whether exponential backoff retry is appropriate.
        status_code: Upstream HTTP status code if known.
        retry_after_s: Upstream Retry-After hint in seconds if provided.
        error_kind: Machine-readable category (rate_limit | quota_exhausted |
                    auth_error | invalid_model | timeout | provider_unavailable | unknown).
    """

    def __init__(
        self,
        message: str,
        model: str = "",
        job_id: str = "",
        is_retryable: bool = True,
        status_code: Optional[int] = None,
        retry_after_s: Optional[float] = None,
        error_kind: str = "unknown",
    ) -> None:
        super().__init__(message)
        self.model = model
        self.job_id = job_id
        self.is_retryable = is_retryable
        self.status_code = status_code
        self.retry_after_s = retry_after_s
        self.error_kind = error_kind


def classify_exception(exc: Exception, model: str = "", job_id: str = "") -> WorkerError:
    """
    Classify raw SDK or HTTP exceptions into a structured WorkerError.
    Distinguishes permanent errors (401/402/403/404) from retryable ones (429/503/timeout).
    """
    if isinstance(exc, WorkerError):
        return exc

    if isinstance(exc, asyncio.TimeoutError):
        return WorkerError(
            message=f"Request timed out for model {model}",
            model=model,
            job_id=job_id,
            is_retryable=True,
            status_code=504,
            error_kind="timeout",
        )

    status_code: Optional[int] = getattr(exc, "status_code", None)
    if status_code is None:
        resp = getattr(exc, "response", None)
        if resp is not None:
            status_code = getattr(resp, "status_code", None)

    retry_after_s: Optional[float] = None
    resp = getattr(exc, "response", None)
    if resp is not None and hasattr(resp, "headers"):
        ra = resp.headers.get("retry-after") or resp.headers.get("Retry-After")
        if ra is not None:
            try:
                retry_after_s = float(ra)
            except (TypeError, ValueError):
                pass

    msg = str(exc)
    lower = msg.lower()

    # Permanent failures — never retry
    if status_code in (401, 403) or "invalid_api_key" in lower or "api key not valid" in lower:
        return WorkerError(
            message="Authentication failed for provider (check API key configuration).",
            model=model,
            job_id=job_id,
            is_retryable=False,
            status_code=status_code or 401,
            error_kind="auth_error",
        )
    # Retryable rate-limit (check 429 before upsell text like 'billing' in 429 footers)
    if status_code == 429 or "rate_limit" in lower or "rate limit" in lower or "too many requests" in lower:
        is_daily = "per-day" in lower or "per day" in lower or "daily" in lower
        return WorkerError(
            message=f"Rate limit hit for {model}: {msg[:200]}",
            model=model,
            job_id=job_id,
            is_retryable=not is_daily,
            status_code=429,
            retry_after_s=retry_after_s,
            error_kind="quota_exhausted" if is_daily else "rate_limit",
        )
    if status_code == 402 or "insufficient_quota" in lower or "billing" in lower:
        return WorkerError(
            message=f"Provider billing/quota restriction for {model}: {msg[:200]}",
            model=model,
            job_id=job_id,
            is_retryable=False,
            status_code=status_code or 402,
            error_kind="quota_exhausted",
        )
    if status_code == 404 or "model_not_found" in lower or "does not exist" in lower:
        return WorkerError(
            message=f"Model '{model}' is unavailable or unsupported: {msg[:200]}",
            model=model,
            job_id=job_id,
            is_retryable=False,
            status_code=404,
            error_kind="invalid_model",
        )
    if status_code == 400 and "free" in lower:
        return WorkerError(
            message=msg[:250],
            model=model,
            job_id=job_id,
            is_retryable=False,
            status_code=400,
            error_kind="invalid_request",
        )

    # Retryable failures
    if status_code in (500, 502, 503, 504) or "unavailable" in lower or "high demand" in lower:
        return WorkerError(
            message=f"Provider temporarily unavailable for {model}: {msg[:200]}",
            model=model,
            job_id=job_id,
            is_retryable=True,
            status_code=status_code or 503,
            retry_after_s=retry_after_s,
            error_kind="provider_unavailable",
        )

    return WorkerError(
        message=msg[:300],
        model=model,
        job_id=job_id,
        is_retryable=True,
        status_code=status_code,
        retry_after_s=retry_after_s,
        error_kind="unknown",
    )


class BaseWorker(ABC):
    """Abstract base class for LLM provider workers."""

    def __init__(self, model_id: str, semaphore_limit: int = 5) -> None:
        self.model_id = model_id
        self._semaphore_limit = semaphore_limit
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._timeout_s = float(os.getenv("WORKER_TIMEOUT_S", "45.0"))

    @property
    def semaphore(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._semaphore_limit)
        return self._semaphore

    @abstractmethod
    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        ...

    async def execute(self, job: dict) -> tuple[str, JobMetrics]:
        async with self.semaphore:
            return await self.run(job)

    async def _timed_call(
        self,
        fn: Callable[..., Coroutine],
        *args: Any,
        **kwargs: Any,
    ) -> tuple[Any, int]:
        """Wrap an async provider call with timeout protection and monotonic timing."""
        start = time.perf_counter()
        result = await asyncio.wait_for(fn(*args, **kwargs), timeout=self._timeout_s)
        elapsed = time.perf_counter() - start
        latency_ms = int(elapsed * 1000)
        return result, latency_ms
