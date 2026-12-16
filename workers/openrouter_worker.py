"""
workers/openrouter_worker.py — OpenRouterWorker: OpenRouter Free-Tier LLM provider.

Uses AsyncOpenAI pointed at https://openrouter.ai/api/v1.
Strictly enforces the free-tier model allowlist (:free suffix or openrouter/free)
so it never accidentally routes to paid endpoints.
"""

import os
from typing import Optional

from openai import AsyncOpenAI

from workers.base_worker import BaseWorker, WorkerError, classify_exception
from workers.metrics import JobMetrics
from workers.registry import get_model


class OpenRouterWorker(BaseWorker):
    """Worker implementation for OpenRouter free-tier models."""

    BASE_URL = "https://openrouter.ai/api/v1"

    def __init__(self, model_id: str, semaphore_limit: int = 2) -> None:
        super().__init__(model_id, semaphore_limit)
        self._client: Optional[AsyncOpenAI] = None

    def _assert_free_model(self, job_id: str) -> None:
        if not (self.model_id.endswith(":free") or self.model_id == "openrouter/free"):
            raise WorkerError(
                message=f"OpenRouterWorker refuses non-free model '{self.model_id}'.",
                model=self.model_id,
                job_id=job_id,
                is_retryable=False,
                status_code=400,
                error_kind="invalid_model",
            )

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
            self._client = AsyncOpenAI(
                api_key=api_key,
                base_url=self.BASE_URL,
                default_headers={
                    "HTTP-Referer": os.getenv("OPENROUTER_REFERER", "https://modelbench.local"),
                    "X-Title": os.getenv("OPENROUTER_TITLE", "ModelBench"),
                },
            )
        return self._client

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        job_id = str(job.get("job_id", ""))
        prompt = job.get("prompt", "")
        self._assert_free_model(job_id)

        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        if not api_key:
            raise WorkerError(
                message="OPENROUTER_API_KEY is not configured.",
                model=self.model_id,
                job_id=job_id,
                is_retryable=False,
                status_code=401,
                error_kind="auth_error",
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
                served_model=getattr(response, "model", None),
            )
            return response_text, metrics

        except WorkerError:
            raise
        except Exception as e:
            raise classify_exception(e, model=self.model_id, job_id=job_id) from e
