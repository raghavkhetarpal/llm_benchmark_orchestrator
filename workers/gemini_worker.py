"""
workers/gemini_worker.py — GeminiWorker: Google Gemini LLM provider implementation.

Uses the google.genai SDK (.aio.models.generate_content) with explicit timeout,
max_output_tokens cap, temperature forwarding, and WorkerError classification.
"""

import os
from typing import Any

from google import genai
from google.genai import types

from workers.base_worker import BaseWorker, WorkerError, classify_exception
from workers.metrics import JobMetrics
from workers.registry import get_model


class GeminiWorker(BaseWorker):
    """Worker implementation for Google Gemini models."""

    def __init__(self, model_id: str, semaphore_limit: int = 3) -> None:
        super().__init__(model_id, semaphore_limit)
        self._client: Any = None

    def _get_client(self) -> Any:
        if self._client is None:
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            self._client = genai.Client(api_key=api_key)
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        job_id = str(job.get("job_id", ""))
        prompt = job.get("prompt", "")

        try:
            client = self._get_client()
            spec = get_model(self.model_id)
            default_max = spec.default_max_tokens if spec else 1024
            max_cap = int(os.getenv("MAX_OUTPUT_TOKENS", "2048"))
            max_tokens = min(int(job.get("max_tokens") or default_max), max_cap)

            cfg_kwargs: dict[str, Any] = {"max_output_tokens": max_tokens}
            if "temperature" in job and job["temperature"] is not None:
                cfg_kwargs["temperature"] = float(job["temperature"])

            response, latency_ms = await self._timed_call(
                client.aio.models.generate_content,
                model=self.model_id,
                contents=prompt,
                config=types.GenerateContentConfig(**cfg_kwargs),
            )

            response_text = ""
            if getattr(response, "text", None):
                response_text = response.text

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
            raise classify_exception(e, model=self.model_id, job_id=job_id) from e
