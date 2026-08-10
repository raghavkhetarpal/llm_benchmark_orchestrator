"""
workers/groq_worker.py — GroqWorker: Groq LLM provider implementation.

Primary worker for development (free tier, fast ~640ms p50).
Uses the Groq Python SDK's AsyncGroq client.

All SDK exceptions are caught and re-raised as WorkerError.
"""

import os
from typing import Any

from groq import AsyncGroq

from workers.base_worker import BaseWorker, WorkerError
from workers.metrics import JobMetrics


class GroqWorker(BaseWorker):
    """
    Worker implementation for Groq-hosted models (e.g. llama3-70b-8192).

    Uses AsyncGroq for non-blocking API calls. The semaphore in
    BaseWorker.execute() caps concurrency per the WORKER_SEMAPHORE_GROQ
    environment variable.
    """

    def __init__(self, model_id: str, semaphore_limit: int = 10) -> None:
        super().__init__(model_id, semaphore_limit)
        # Client is created lazily — does not crash if GROQ_API_KEY is
        # missing at import time. Fails at call time instead.
        self._client: AsyncGroq | None = None

    def _get_client(self) -> AsyncGroq:
        """Lazily initialize the Groq client."""
        if self._client is None:
            api_key = os.getenv("GROQ_API_KEY", "")
            self._client = AsyncGroq(api_key=api_key)
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Execute a Groq API call for the given job.

        Args:
            job: Dict with 'job_id' and 'prompt' keys.

        Returns:
            Tuple of (response_text, JobMetrics).

        Raises:
            WorkerError: On any Groq SDK or processing failure.
        """
        job_id = job.get("job_id", "")
        prompt = job.get("prompt", "")

        try:
            client = self._get_client()

            kwargs = {
                "model": self.model_id,
                "messages": [{"role": "user", "content": prompt}]
            }
            if "temperature" in job:
                kwargs["temperature"] = job["temperature"]

            response, latency_ms = await self._timed_call(
                client.chat.completions.create,
                **kwargs
            )

            # Extract response text
            response_text = response.choices[0].message.content or ""

            # Extract token usage
            tokens_used = None
            if response.usage is not None:
                tokens_used = response.usage.total_tokens

            metrics = JobMetrics(
                job_id=job_id,
                model=self.model_id,
                latency_ms=latency_ms,
                tokens_used=tokens_used,
                retry_count=job.get("retry_count", 0),
            )

            return response_text, metrics

        except WorkerError:
            raise
        except Exception as e:
            raise WorkerError(
                message=str(e),
                model=self.model_id,
                job_id=job_id,
            ) from e
