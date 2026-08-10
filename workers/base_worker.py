"""
workers/base_worker.py — Abstract BaseWorker and WorkerError.

BaseWorker is the ABC for all LLM provider workers. Concrete workers
(GroqWorker, OpenAIWorker, GeminiWorker) implement run().

WorkerError is the only exception that should escape any worker.
All raw SDK exceptions must be caught and re-raised as WorkerError.

Concurrency is controlled by an asyncio.Semaphore per worker instance.
_timed_call() captures wall-clock latency using time.perf_counter()
(monotonic, high-resolution).
"""

import asyncio
import time
from abc import ABC, abstractmethod
from typing import Any, Callable, Coroutine, Optional

from workers.metrics import JobMetrics


class WorkerError(Exception):
    """
    The only exception type that should escape any worker.

    All concrete workers must catch raw SDK exceptions and re-raise
    them as WorkerError so the dispatcher has a uniform error contract.
    """

    def __init__(self, message: str, model: str = "", job_id: str = "") -> None:
        super().__init__(message)
        self.model = model
        self.job_id = job_id


class BaseWorker(ABC):
    """
    Abstract base class for LLM provider workers.

    Subclasses implement run() with provider-specific API logic.
    execute() manages the semaphore and delegates to run().

    Args:
        model_id: The model identifier (e.g. 'gpt-4o', 'llama3-70b-8192').
        semaphore_limit: Max concurrent in-flight API calls for this worker.
    """

    def __init__(self, model_id: str, semaphore_limit: int = 5) -> None:
        self.model_id = model_id
        self._semaphore_limit = semaphore_limit
        self._semaphore: Optional[asyncio.Semaphore] = None

    @property
    def semaphore(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self._semaphore_limit)
        return self._semaphore

    @abstractmethod
    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Execute the LLM API call for a job.

        Must be implemented by concrete workers. Should:
        1. Build the API request from job["prompt"]
        2. Call the provider SDK
        3. Capture response text and metrics
        4. Return (response_text, JobMetrics)
        5. Raise WorkerError on any failure — never let raw SDK
           exceptions bubble up

        Args:
            job: Job dict with at minimum 'job_id' and 'prompt'.

        Returns:
            Tuple of (response_text, JobMetrics).

        Raises:
            WorkerError: On any API or processing failure.
        """
        ...

    async def execute(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Execute a job with semaphore-controlled concurrency.

        Acquires the semaphore before calling run(), releases it in
        all cases (success or failure) via async with.

        Args:
            job: Job dict.

        Returns:
            Tuple of (response_text, JobMetrics) from run().

        Raises:
            WorkerError: If run() fails.
        """
        async with self.semaphore:
            return await self.run(job)

    async def _timed_call(
        self,
        fn: Callable[..., Coroutine],
        *args: Any,
        **kwargs: Any,
    ) -> tuple[Any, int]:
        """
        Wrap an async function call and capture wall-clock latency.

        Uses time.perf_counter() for monotonic, high-resolution timing.

        Args:
            fn: The async callable to time.
            *args: Positional args passed to fn.
            **kwargs: Keyword args passed to fn.

        Returns:
            Tuple of (result, latency_ms).
        """
        start = time.perf_counter()
        result = await fn(*args, **kwargs)
        elapsed = time.perf_counter() - start
        latency_ms = int(elapsed * 1000)
        return result, latency_ms
