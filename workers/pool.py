"""
workers/pool.py — WorkerPool and pool_registry built from centralized MODEL_REGISTRY.

WorkerPool wraps a BaseWorker subclass with active-count tracking for
utilization reporting. Concurrency is controlled by the asyncio.Semaphore
inside BaseWorker.
"""

import asyncio
from typing import Any, Optional, Type

from workers.base_worker import BaseWorker
from workers.gemini_worker import GeminiWorker
from workers.groq_worker import GroqWorker
from workers.metrics import JobMetrics
from workers.openai_worker import OpenAIWorker
from workers.openrouter_worker import OpenRouterWorker
from workers.registry import MODEL_REGISTRY


PROVIDER_WORKER_CLASSES: dict[str, Type[BaseWorker]] = {
    "groq": GroqWorker,
    "gemini": GeminiWorker,
    "openrouter": OpenRouterWorker,
    "openai": OpenAIWorker,
}


class WorkerPool:
    """Manages a single BaseWorker instance with active-count utilization tracking."""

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
        async with self._lock:
            self._active += 1
        try:
            return await self._worker.execute(job)
        finally:
            async with self._lock:
                self._active -= 1

    def utilization(self) -> dict[str, Any]:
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
        return self._worker


def build_pool_registry() -> dict[str, WorkerPool]:
    """Build pool_registry dynamically from MODEL_REGISTRY."""
    registry: dict[str, WorkerPool] = {}
    for model_id, spec in MODEL_REGISTRY.items():
        worker_cls = PROVIDER_WORKER_CLASSES.get(spec.provider)
        if worker_cls is not None:
            registry[model_id] = WorkerPool(worker_cls, model_id, spec.concurrency)
    return registry


pool_registry: dict[str, WorkerPool] = build_pool_registry()
