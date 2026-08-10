"""
workers/openai_worker.py — OpenAIWorker: OpenAI LLM provider implementation.

Uses the OpenAI Python SDK's AsyncOpenAI client.
All SDK exceptions are caught and re-raised as WorkerError.
"""

import os
from typing import Any

from openai import AsyncOpenAI

from workers.base_worker import BaseWorker, WorkerError
from workers.metrics import JobMetrics


class OpenAIWorker(BaseWorker):
    """
    Worker implementation for OpenAI models (e.g. gpt-4o, gpt-4o-mini).

    Uses AsyncOpenAI for non-blocking API calls. The semaphore in
    BaseWorker.execute() caps concurrency per the WORKER_SEMAPHORE_OPENAI
    environment variable.
    """

    def __init__(self, model_id: str, semaphore_limit: int = 5) -> None:
        super().__init__(model_id, semaphore_limit)
        # Client is created lazily — does not crash if OPENAI_API_KEY is
        # missing at import time. Fails at call time instead.
        self._client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        """Lazily initialize the OpenAI client."""
        if self._client is None:
            api_key = os.getenv("OPENAI_API_KEY", "")
            self._client = AsyncOpenAI(api_key=api_key)
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Execute an OpenAI API call for the given job.

        Args:
            job: Dict with 'job_id' and 'prompt' keys.

        Returns:
            Tuple of (response_text, JobMetrics).

        Raises:
            WorkerError: On any OpenAI SDK or processing failure.
        """
        job_id = job.get("job_id", "")
        prompt = job.get("prompt", "")

        try:
            client = self._get_client()

            response, latency_ms = await self._timed_call(
                client.chat.completions.create,
                model=self.model_id,
                messages=[{"role": "user", "content": prompt}],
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
