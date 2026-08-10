"""
scheduler/retry.py — ExponentialBackoff and DeadLetterQueue.

ExponentialBackoff: next_delay(attempt) returns base^attempt seconds.
DeadLetterQueue: uses asyncio.Lock (accessed from the async dispatcher).
"""

import asyncio
import os
from typing import Any, Optional


class ExponentialBackoff:
    """
    Computes exponential backoff delays for job retries.

    next_delay(attempt) returns base^attempt seconds:
        attempt 0 → 1s  (2^0)
        attempt 1 → 2s  (2^1)
        attempt 2 → 4s  (2^2)
    """

    def __init__(
        self,
        base: int = 2,
        max_retries: Optional[int] = None,
    ) -> None:
        self.base = base
        self.max_retries = max_retries or int(os.getenv("MAX_RETRIES", "3"))

    def next_delay(self, attempt: int) -> float:
        """
        Return the backoff delay in seconds for the given attempt number.

        Args:
            attempt: Zero-indexed attempt number.

        Returns:
            Delay in seconds: base^attempt.
        """
        return float(self.base ** attempt)

    def should_retry(self, attempt: int) -> bool:
        """
        Return True if the attempt number is within the retry limit.

        Args:
            attempt: Zero-indexed current attempt number.
        """
        return attempt < self.max_retries


class DeadLetterQueue:
    """
    Queue for jobs that have exceeded the maximum retry attempts.

    Uses asyncio.Lock since it is accessed from the async dispatcher.
    Jobs pushed here can be inspected and drained manually.
    """

    def __init__(self) -> None:
        self._jobs: list[dict] = []
        self._lock = asyncio.Lock()

    async def push(self, job: dict) -> None:
        """Push a failed job to the dead-letter queue."""
        async with self._lock:
            self._jobs.append(job)

    async def drain(self) -> list[dict]:
        """
        Remove and return all jobs from the dead-letter queue.

        Returns:
            List of all dead-lettered job dicts.
        """
        async with self._lock:
            drained = list(self._jobs)
            self._jobs.clear()
            return drained

    def count(self) -> int:
        """
        Return the current number of jobs in the dead-letter queue.

        This is a synchronous read — safe because list length is atomic
        in CPython and the DLQ is only appended to under the async lock.
        """
        return len(self._jobs)
