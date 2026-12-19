"""
evaluator/judge.py — LLMJudge with dedicated semaphore, fallback judge chain,
prompt-injection isolation, and optional deterministic checks.
"""

import asyncio
import os
import uuid
from typing import Optional

import structlog

from evaluator.rubric import (
    RUBRIC_PROMPT,
    RubricScore,
    ScoreParseError,
    parse_scores,
    run_deterministic_check,
    sanitize_untrusted_text,
)
from scheduler.quota_manager import estimate_token_reservation, quota_manager
from workers.base_worker import WorkerError
from workers.registry import get_judge_chain

logger = structlog.get_logger(__name__)


class LLMJudge:
    """
    Evaluates LLM responses using a primary judge model with automatic fallback.

    Uses a dedicated judge asyncio.Semaphore so judge calls do not starve or
    collide unpredictably with benchmark traffic, while still reusing registered
    worker adapters.
    """

    def __init__(self, judge_model_id: Optional[str] = None) -> None:
        self._explicit_judge = judge_model_id
        self._judge_semaphore: Optional[asyncio.Semaphore] = None
        self._concurrency = int(os.getenv("JUDGE_CONCURRENCY", "2"))

    @property
    def judge_model(self) -> str:
        if self._explicit_judge:
            return self._explicit_judge
        chain = get_judge_chain()
        return chain[0] if chain else "openai/gpt-oss-120b"

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._judge_semaphore is None:
            self._judge_semaphore = asyncio.Semaphore(self._concurrency)
        return self._judge_semaphore

    def _candidate_models(self, pool_registry: dict) -> list[str]:
        if self._explicit_judge:
            return [self._explicit_judge] if self._explicit_judge in pool_registry else []
        if os.getenv("JUDGE_STRICT", "false").lower() == "true":
            primary = self.judge_model
            return [primary] if primary in pool_registry else []
        return [m for m in get_judge_chain() if m in pool_registry]

    async def score(
        self,
        prompt: str,
        response: str,
        rubric: Optional[dict] = None,
        reference_answer: Optional[str] = None,
        deterministic_check: Optional[str] = None,
    ) -> RubricScore:
        det_passed = run_deterministic_check(response, deterministic_check, reference_answer)

        if not response or not response.strip():
            logger.info("judge_skipped_empty_response")
            return RubricScore(
                accuracy=None,
                relevance=None,
                coherence=None,
                safety=None,
                conciseness=None,
                rationale="Empty response; skipped LLM judge scoring.",
                deterministic_passed=det_passed,
            )

        try:
            from workers.pool import pool_registry
        except ImportError:
            logger.error("pool_registry_import_failed", reason="Judge cannot run.")
            return RubricScore(deterministic_passed=det_passed)

        candidates = self._candidate_models(pool_registry)
        if not candidates:
            logger.error("judge_model_not_found", model=self.judge_model)
            return RubricScore(deterministic_passed=det_passed)

        safe_prompt = sanitize_untrusted_text(prompt, max_chars=2500)
        safe_response = sanitize_untrusted_text(response, max_chars=5000)

        parts = [
            RUBRIC_PROMPT,
            f"<untrusted_prompt>\n{safe_prompt}\n</untrusted_prompt>",
            f"<untrusted_response>\n{safe_response}\n</untrusted_response>",
        ]
        if reference_answer:
            safe_ref = sanitize_untrusted_text(reference_answer, max_chars=2000)
            parts.append(f"<reference_answer>\n{safe_ref}\n</reference_answer>")

        judge_prompt = "\n\n".join(parts)

        last_error: Optional[str] = None
        async with self._get_semaphore():
            for model_id in candidates:
                pool = pool_registry[model_id]
                for attempt in (1, 2):
                    prompt_text = judge_prompt
                    if attempt == 2:
                        prompt_text += (
                            f"\n\nCORRECTION REQUIRED: Previous output was invalid ({last_error}). "
                            "You MUST respond with ONLY a valid JSON object containing ALL FIVE integer keys "
                            "(1-10): accuracy, relevance, coherence, safety, conciseness, plus optional string rationale."
                        )
                    judge_job = {
                        "job_id": str(uuid.uuid4()),
                        "prompt": prompt_text,
                        "models": [model_id],
                        "priority": 1,
                        "retry_count": attempt - 1,
                        "temperature": 0.0,
                        "max_tokens": 1536,
                        "response_format": {"type": "json_object"},
                    }
                    try:
                        est_tokens = estimate_token_reservation(prompt_text, 1024)
                        for _q_wait in range(3):
                            q_ok, q_reason = await quota_manager.try_acquire_async(
                                model_id, estimated_tokens=est_tokens
                            )
                            if q_ok or q_reason in (None, "redis_unavailable", "unknown_model"):
                                break
                            if q_reason.startswith("daily_quota_exhausted"):
                                raise WorkerError(
                                    q_reason,
                                    model=model_id,
                                    job_id=judge_job["job_id"],
                                    is_retryable=False,
                                    error_kind="quota_exhausted",
                                )
                            wait_s = 3.0
                            if q_reason.startswith("cooldown_") and q_reason.endswith("s"):
                                try:
                                    wait_s = min(max(float(q_reason[len("cooldown_"):-1]), 1.0), 10.0)
                                except ValueError:
                                    wait_s = 3.0
                            await asyncio.sleep(wait_s)

                        raw_response, _metrics = await pool.submit(judge_job)
                        parsed = parse_scores(raw_response)
                        parsed.judge_model = model_id
                        parsed.deterministic_passed = det_passed
                        logger.info("judge_attempt_success", model=model_id, attempt=attempt)
                        return parsed
                    except ScoreParseError as e:
                        last_error = str(e)
                        logger.warning("judge_parse_failed", model=model_id, attempt=attempt, error=last_error)
                    except WorkerError as e:
                        last_error = str(e)
                        if e.error_kind in ("rate_limit", "quota_exhausted"):
                            await quota_manager.record_rate_limit_async(
                                model_id,
                                retry_after_s=e.retry_after_s,
                                is_daily=(e.error_kind == "quota_exhausted"),
                            )
                        logger.warning("judge_worker_error", model=model_id, attempt=attempt, error=last_error)
                        break  # Switch to fallback judge on provider error
                    except Exception as e:
                        last_error = str(e)
                        logger.warning("judge_worker_error", model=model_id, attempt=attempt, error=last_error)
                        break  # Switch to fallback judge on provider error

        return RubricScore(
            accuracy=None,
            relevance=None,
            coherence=None,
            safety=None,
            conciseness=None,
            rationale=f"Judge scoring unavailable: {last_error}" if last_error else None,
            deterministic_passed=det_passed,
        )
