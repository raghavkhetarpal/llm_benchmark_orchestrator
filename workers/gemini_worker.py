"""
workers/gemini_worker.py — GeminiWorker: Google Gemini LLM provider implementation.

Uses the google.genai SDK.
All SDK exceptions are caught and re-raised as WorkerError.
"""

import os
from typing import Any

from google import genai
from google.genai import types

from workers.base_worker import BaseWorker, WorkerError
from workers.metrics import JobMetrics


class GeminiWorker(BaseWorker):
    """
    Worker implementation for Google Gemini models (e.g. gemini-1.5-flash).

    The google.genai SDK provides an async client (.aio).
    The semaphore in BaseWorker.execute() caps concurrency per the 
    WORKER_SEMAPHORE_GEMINI environment variable.
    """

    def __init__(self, model_id: str, semaphore_limit: int = 5) -> None:
        super().__init__(model_id, semaphore_limit)
        self._client: Any = None

    def _get_client(self) -> Any:
        """Lazily configure the Gemini SDK client."""
        if self._client is None:
            api_key = os.getenv("GEMINI_API_KEY", "")
            self._client = genai.Client(api_key=api_key)
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        """
        Execute a Gemini API call for the given job.

        Args:
            job: Dict with 'job_id' and 'prompt' keys.

        Returns:
            Tuple of (response_text, JobMetrics).

        Raises:
            WorkerError: On any Gemini SDK or processing failure.
        """
        job_id = job.get("job_id", "")
        prompt = job.get("prompt", "")

        try:
            client = self._get_client()

            kwargs = {}
            if "temperature" in job:
                kwargs["config"] = types.GenerateContentConfig(
                    temperature=job["temperature"]
                )

            response, latency_ms = await self._timed_call(
                client.aio.models.generate_content,
                model=self.model_id,
                contents=prompt,
                **kwargs
            )

            # Extract response text
            response_text = ""
            if response.text:
                response_text = response.text

            # Extract token usage
            tokens_used = None
            if hasattr(response, "usage_metadata") and response.usage_metadata is not None:
                tokens_used = response.usage_metadata.total_token_count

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
