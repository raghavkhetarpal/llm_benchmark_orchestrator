"""
workers/pool.py — WorkerPool and pool_registry.

WorkerPool wraps a BaseWorker subclass with active-count tracking for
utilization reporting. Concurrency is controlled by the asyncio.Semaphore
inside BaseWorker — no ThreadPoolExecutor needed since execute() is a
native coroutine.

pool_registry is a module-level dict keyed by model_id. It is safe to
import even if API keys are missing — workers fail at call time, not at
instantiation.
"""

import asyncio
import os
from typing import Any, Type

from workers.base_worker import BaseWorker, WorkerError
from workers.metrics import JobMetrics
from workers.groq_worker import GroqWorker
from workers.openai_worker import OpenAIWorker
from workers.gemini_worker import GeminiWorker


class WorkerPool:
    """
    Manages a single BaseWorker instance with utilization tracking.

    submit(job) delegates to worker.execute(job) while maintaining
    an active-count for observability (GET /metrics/queue endpoint).

    Args:
        worker_class: A BaseWorker subclass (e.g. GroqWorker).
        model_id: Model identifier (e.g. 'llama3-70b-8192').
        concurrency: Semaphore limit for concurrent API calls.
    """

    def __init__(
        self,
        worker_class: Type[BaseWorker],
        model_id: str,
        concurrency: int,
    ) -> None:
        self._worker = worker_class(model_id, concurrency)
        self._model_id = model_id
        self._concurrency = concurrency
        self._active = 0
        self._lock_obj: Optional[asyncio.Lock] = None

    @property
    def _lock(self) -> asyncio.Lock:
        if self._lock_obj is None:
            self._lock_obj = asyncio.Lock()
        return self._lock_obj

    async def submit(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Submit a job to the worker with active-count tracking.

        Increments the active counter before execution and decrements
        it in a finally block to ensure accuracy even on failure.

        Args:
            job: Job dict with 'job_id' and 'prompt'.

        Returns:
            Tuple of (response_text, JobMetrics) from the worker.

        Raises:
            WorkerError: If the worker execution fails.
        """
        async with self._lock:
            self._active += 1
        try:
            return await self._worker.execute(job)
        finally:
            async with self._lock:
                self._active -= 1

    def utilization(self) -> dict[str, Any]:
        """
        Return current utilization stats for this pool.

        Returns:
            Dict with 'active', 'capacity', and 'utilization_pct' keys.
        """
        return {
            "active": self._active,
            "capacity": self._concurrency,
            "utilization_pct": round(
                self._active / self._concurrency * 100
            ) if self._concurrency > 0 else 0,
        }

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def worker(self) -> BaseWorker:
        """Expose the underlying worker for testing."""
        return self._worker


# ---------------------------------------------------------------------------
# Module-level pool registry
# ---------------------------------------------------------------------------
# Safe to import even if API keys are not set — workers use lazy client
# initialization and fail at call time, not at instantiation.

pool_registry: dict[str, WorkerPool] = {
    "llama-3.3-70b-versatile": WorkerPool(
        GroqWorker,
        "llama-3.3-70b-versatile",
        int(os.getenv("WORKER_SEMAPHORE_GROQ", "10")),
    ),
    "llama-3.1-8b-instant": WorkerPool(
        GroqWorker,
        "llama-3.1-8b-instant",
        int(os.getenv("WORKER_SEMAPHORE_GROQ", "10")),
    ),
    "gpt-4o": WorkerPool(
        OpenAIWorker,
        "gpt-4o",
        int(os.getenv("WORKER_SEMAPHORE_OPENAI", "5")),
    ),
    "gemini-3.5-flash": WorkerPool(
        GeminiWorker,
        "gemini-3.5-flash",
        int(os.getenv("WORKER_SEMAPHORE_GEMINI", "5")),
    ),
}
