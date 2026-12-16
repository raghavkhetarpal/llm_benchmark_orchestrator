"""
workers/openai_worker.py — OpenAIWorker: Optional BYOK OpenAI provider.

Disabled by default unless ENABLE_PAID_MODELS=true because OpenAI API
requires prepaid billing (no permanent free tier).
"""

import os
from typing import Optional

from openai import AsyncOpenAI

from workers.base_worker import BaseWorker, WorkerError, classify_exception
from workers.metrics import JobMetrics
from workers.registry import get_model


class OpenAIWorker(BaseWorker):
    """Worker implementation for OpenAI models (optional BYOK)."""

    def __init__(self, model_id: str, semaphore_limit: int = 3) -> None:
        super().__init__(model_id, semaphore_limit)
        self._client: Optional[AsyncOpenAI] = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            api_key = os.getenv("OPENAI_API_KEY", "").strip()
            self._client = AsyncOpenAI(api_key=api_key)
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        job_id = str(job.get("job_id", ""))
        prompt = job.get("prompt", "")

        if os.getenv("ENABLE_PAID_MODELS", "false").lower() != "true" and not job.get("allow_paid", False):
            raise WorkerError(
                message=f"Model '{self.model_id}' requires paid OpenAI billing and is disabled by default (set ENABLE_PAID_MODELS=true to opt in).",
                model=self.model_id,
                job_id=job_id,
                is_retryable=False,
                status_code=402,
                error_kind="quota_exhausted",
            )

        try:
            client = self._get_client()
            spec = get_model(self.model_id)
            default_max = spec.default_max_tokens if spec else 1024
            max_cap = int(os.getenv("MAX_OUTPUT_TOKENS", "2048"))
            max_tokens = min(int(job.get("max_tokens") or default_max), max_cap)

            kwargs: dict = {
                "model": self.model_id,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
            }
            if "temperature" in job and job["temperature"] is not None:
                kwargs["temperature"] = float(job["temperature"])

            response, latency_ms = await self._timed_call(
                client.chat.completions.create,
                **kwargs,
            )

            response_text = ""
            if response.choices:
                response_text = response.choices[0].message.content or ""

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
            raise classify_exception(e, model=self.model_id, job_id=job_id) from e
