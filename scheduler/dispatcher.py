"""
scheduler/dispatcher.py — Dispatcher: pulls from HeapPriorityQueue,
routes jobs to worker pools through WeightedFairQueue.

Runs as a single asyncio.Task (not a thread). Uses await asyncio.sleep()
in the dispatch loop to avoid blocking the event loop.

On WorkerError: increments job retry_count, re-pushes with backoff delay
if under MAX_RETRIES, else pushes to DeadLetterQueue.

After a successful worker call the dispatcher persists the result, records
latency in TimescaleDB, invokes the LLM judge for rubric scoring, persists
the score, runs regression detection, and finally checks whether all models
for the job have completed to flip the job status to 'done'.
"""

import asyncio
import structlog
import os
import time
import uuid as _uuid
from typing import Any, Optional

from scheduler.heap_queue import HeapPriorityQueue
from scheduler.fair_queue import WeightedFairQueue
from scheduler.retry import ExponentialBackoff, DeadLetterQueue
from workers.base_worker import WorkerError

logger = structlog.get_logger(__name__)


class Dispatcher:
    """
    Central job dispatcher that connects the priority queue to worker pools.

    Lifecycle:
        1. Created with references to the heap queue, fair queue, and DLQ.
        2. start() launches the dispatch loop as an asyncio.Task.
        3. The loop pops jobs from the heap, checks fair-queue tokens,
           and dispatches to the correct worker pool.
        4. stop() cancels the task and waits for clean shutdown.
    """

    def __init__(
        self,
        heap_queue: HeapPriorityQueue,
        fair_queue: WeightedFairQueue,
        dead_letter_queue: Optional[DeadLetterQueue] = None,
        backoff: Optional[ExponentialBackoff] = None,
        refill_interval_s: float = 1.0,
        judge: Optional[Any] = None,
        regression_detector: Optional[Any] = None,
    ) -> None:
        self._heap = heap_queue
        self._fair = fair_queue
        self._dlq = dead_letter_queue or DeadLetterQueue()
        self._backoff = backoff or ExponentialBackoff()
        self._refill_interval_s = refill_interval_s
        self._judge = judge
        self._regression = regression_detector

        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._last_refill = 0.0

    @property
    def dead_letter_queue(self) -> DeadLetterQueue:
        """Expose the DLQ for metrics/observability."""
        return self._dlq

    def start(self) -> asyncio.Task:
        """
        Start the dispatch loop as a background asyncio.Task.

        Returns the task handle for lifecycle management.
        """
        self._running = True
        self._task = asyncio.create_task(self._dispatch_loop())
        logger.info("dispatcher_started")
        return self._task

    async def stop(self, timeout: float = 30.0) -> None:
        """
        Stop the dispatcher gracefully.

        Cancels the dispatch task and waits up to `timeout` seconds
        for it to finish.
        """
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=timeout)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._task = None
        logger.info("dispatcher_stopped")

    async def _dispatch_loop(self) -> None:
        """
        Main dispatch loop. Runs until stop() is called.

        Uses a non-blocking polling approach: tries to pop from the heap
        with a short timeout, then sleeps briefly to yield back to the
        event loop.
        """
        loop = asyncio.get_running_loop()

        while self._running:
            try:
                # Periodically refill fair-queue tokens
                now = time.time()
                if now - self._last_refill >= self._refill_interval_s:
                    self._fair.refill()
                    self._last_refill = now

                # Try to pop a job (non-blocking from async context)
                try:
                    job = await loop.run_in_executor(
                        None, lambda: self._heap.pop(timeout=0.05)
                    )
                except IndexError:
                    # Queue empty — sleep and retry
                    await asyncio.sleep(0.01)
                    continue

                logger.info("popped_job_from_heap", job_id=job.get("job_id"))

                # Dispatch the job to each model it targets
                models = job.get("models", [])
                logger.info("job_targets_models", job_id=job.get("job_id"), models=models)
                for model in models:
                    logger.info("calling_dispatch_single", job_id=job.get("job_id"), model=model)
                    await self._dispatch_single(job, model)
            except Exception as e:
                logger.error("dispatcher_loop_crashed", error=str(e), exc_info=True)
                if 'job' in locals() and job is not None:
                    crash_count = job.get("loop_crash_count", 0) + 1
                    job["loop_crash_count"] = crash_count
                    if crash_count >= 3:
                        logger.error("job_max_loop_crashes", job_id=job.get("job_id"), crash_count=crash_count)
                        # We push directly to DLQ without going through _handle_worker_error
                        # since this is a system-level dispatch loop crash, not a worker failure.
                        # Note: This means it might not mark the job as 'completed_with_errors' 
                        # but protects the system from poison pills.
                        await self._dlq.push(job)
                    else:
                        # Re-queue the job so it isn't silently dropped
                        priority = job.get("priority", 5)
                        self._heap.push(job, priority)
                        logger.warning("requeued_after_crash", job_id=job.get("job_id"), crash_count=crash_count)
                await asyncio.sleep(1)

    async def _dispatch_single(self, job: dict, model: str) -> None:
        """
        Dispatch a single job to a specific model's worker pool.

        On success: persist result → record latency → judge score →
        persist score → regression check → check job completion.

        On failure: retry with backoff or send to DLQ.
        """
        logger.info("inside_dispatch_single", job_id=job.get("job_id"), model=model)
        
        # Import pool_registry at call time to avoid import-time crashes.
        try:
            from workers.pool import pool_registry
        except ImportError:
            logger.warning(
                "pool_registry_not_available_requeuing",
                job_id=job.get("job_id", "?"), model=model,
            )
            import copy
            retry_job = copy.deepcopy(job)
            retry_job["models"] = [model]
            self._heap.push(retry_job, retry_job.get("priority", 5))
            return

        # Check if this model has a registered worker pool
        if model not in pool_registry:
            logger.error(
                "no_worker_pool_registered_failing",
                model=model, job_id=job.get("job_id", "?"),
            )
            await self._handle_worker_error(
                job, model, WorkerError(f"Model '{model}' is not registered", model=model)
            )
            return

        # Check fair-queue tokens
        if not self._fair.can_dispatch(model):
            import copy
            retry_job = copy.deepcopy(job)
            retry_job["models"] = [model]
            priority = retry_job.get("priority", 5)
            self._heap.push(retry_job, priority)
            logger.debug(
                "fair_queue_throttled_requeued",
                model=model, job_id=job.get("job_id", "?"),
            )
            return

        import uuid as _uuid
        job_id_str = job.get("job_id", "")
        if job_id_str:
            try:
                job_uuid = _uuid.UUID(job_id_str)
                from db.postgres import get_pool
                db_pool = await get_pool()
                exists = await db_pool.fetchval(
                    "SELECT 1 FROM results WHERE job_id = $1 AND model = $2",
                    job_uuid, model
                )
                if exists:
                    logger.warning("guard_result_exists_skipping", job_id=str(job_uuid), model=model)
                    return
            except Exception as e:
                logger.error("guard_check_failed", job_id=str(job_uuid), model=model, error=str(e))

        # Consume a token
        self._fair.consume(model)

        # Submit to worker pool
        try:
            response_text, metrics = await pool_registry[model].submit(job)
            logger.info(
                "dispatched_job",
                job_id=job.get("job_id", "?"), model=model, latency_ms=metrics.latency_ms or 0,
            )
        except WorkerError as e:
            await self._handle_worker_error(job, model, e)
            return
        except Exception as e:
            logger.error(
                "unexpected_dispatch_error",
                job_id=job.get("job_id", "?"), model=model, error=str(e),
            )
            await self._handle_worker_error(
                job, model, WorkerError(str(e), model=model)
            )
            return

        # --- Result persistence pipeline ---
        await self._persist_and_score(job, model, response_text, metrics)

    async def _persist_and_score(
        self, job: dict, model: str, response_text: str, metrics: Any,
    ) -> None:
        """
        Persist the worker result, invoke the judge, persist the score,
        run regression detection, and check whether the job is fully done.

        Each step is wrapped individually so that a failure in scoring
        doesn't lose the already-persisted raw result.
        """
        from db.postgres import (
            insert_result, insert_score, insert_alert,
            update_job_status, get_pool,
        )
        from db.timescale import insert_latency

        job_id_str = job.get("job_id", "")
        try:
            job_uuid = _uuid.UUID(job_id_str)
        except (ValueError, AttributeError):
            logger.error("invalid_job_id", job_id=job_id_str)
            return

        # 1. Mark job as running (idempotent — already running is fine)
        try:
            await update_job_status(job_uuid, "running")
        except Exception as e:
            logger.error("failed_to_update_job_status", error=str(e))

        # 2. Persist the raw result
        result_id = _uuid.uuid4()
        try:
            await insert_result(
                result_id=result_id,
                job_id=job_uuid,
                model=model,
                response=response_text,
                latency_ms=metrics.latency_ms,
                tokens_used=metrics.tokens_used,
                retry_count=metrics.retry_count if hasattr(metrics, "retry_count") else 0,
            )
            logger.info(
                "persisted_result",
                result_id=str(result_id), job_id=job_id_str, model=model,
            )
        except Exception as e:
            logger.error("failed_to_persist_result", job_id=job_id_str, model=model, error=str(e))
            return  # Cannot proceed without a result row

        # 3. Record latency in TimescaleDB hypertable
        try:
            if metrics.latency_ms is not None:
                await insert_latency(
                    job_id=job_uuid,
                    model=model,
                    latency_ms=metrics.latency_ms,
                )
        except Exception as e:
            logger.warning("failed_to_insert_latency", job_id=job_id_str, model=model, error=str(e))

        # 4. Invoke the LLM judge for rubric scoring
        rubric_score = None
        if self._judge is not None:
            try:
                prompt = job.get("prompt", "")
                rubric_score = await self._judge.score(prompt, response_text)
                logger.info(
                    "judge_scored",
                    job_id=job_id_str, model=model,
                    total=rubric_score.total if rubric_score else None,
                )
            except Exception as e:
                logger.error("judge_scoring_failed", job_id=job_id_str, model=model, error=str(e))

        # 5. Persist the score
        score_id = _uuid.uuid4()
        if rubric_score is not None:
            try:
                await insert_score(
                    score_id=score_id,
                    result_id=result_id,
                    model=model,
                    accuracy=rubric_score.accuracy,
                    relevance=rubric_score.relevance,
                    coherence=rubric_score.coherence,
                    safety=rubric_score.safety,
                    conciseness=rubric_score.conciseness,
                )
                logger.info("persisted_score", score_id=str(score_id), result_id=str(result_id))
            except Exception as e:
                logger.error("failed_to_persist_score", result_id=str(result_id), error=str(e))

        # 6. Regression detection
        if self._regression is not None and rubric_score is not None:
            try:
                self._regression.update(model, rubric_score.total)
                alert = self._regression.check(model, rubric_score.total)
                if alert:
                    await insert_alert(
                        alert_id=_uuid.uuid4(),
                        model=model,
                        metric=alert["metric"],
                        delta=alert["delta"],
                        window_avg=alert["window_avg"],
                        current_val=alert["current_val"],
                    )
                    logger.warning(
                        "regression_alert_fired",
                        model=model, delta_pct=alert.get("delta_pct", 0),
                    )
            except Exception as e:
                logger.error("regression_detection_failed", model=model, error=str(e))

        # 7. Check if ALL models for this job have completed
        await self._check_job_completion(job_uuid, job.get("models", []))

    async def _check_job_completion(
        self, job_uuid: _uuid.UUID, expected_models: list[str],
    ) -> None:
        """
        Check if every model in the job's model list now has a result+score
        row. If so, flip the job status to 'done'.
        """
        from db.postgres import get_pool, update_job_status

        try:
            pool = await get_pool()
            row = await pool.fetchrow(
                """
                SELECT 
                    COUNT(DISTINCT r.model) AS completed,
                    COUNT(CASE WHEN left(r.response, 15) = '[Worker Failed]' THEN 1 END) AS errors
                FROM results r
                JOIN scores s ON s.result_id = r.result_id
                WHERE r.job_id = $1
                """,
                job_uuid,
            )
            completed = row["completed"] if row else 0
            errors = row["errors"] if row else 0
            
            if completed >= len(expected_models):
                final_status = "completed_with_errors" if errors > 0 else "done"
                await update_job_status(job_uuid, final_status)
                logger.info("job_status_updated", job_id=str(job_uuid), status=final_status, completed=completed, expected=len(expected_models))
        except Exception as e:
            logger.error("failed_to_check_job_completion", job_id=str(job_uuid), error=str(e))

    async def _handle_worker_error(
        self,
        job: dict,
        model: str,
        error: WorkerError,
    ) -> None:
        """
        Handle a worker failure: retry with backoff or send to DLQ.

        Increments job['retry_count'], checks against MAX_RETRIES.
        If retries remain, re-pushes to heap after a backoff delay.
        If exhausted, pushes to the DeadLetterQueue.
        """
        retry_count = job.get("retry_count", 0)
        job["retry_count"] = retry_count + 1

        if self._backoff.should_retry(retry_count):
            delay = self._backoff.next_delay(retry_count)
            logger.warning(
                "worker_error_retrying",
                job_id=job.get("job_id", "?"), model=model, attempt=retry_count, delay_s=delay, error=str(error),
            )
            # Wait for backoff delay, then re-push
            await asyncio.sleep(delay)
            import copy
            retry_job = copy.deepcopy(job)
            retry_job["models"] = [model]
            self._heap.push(retry_job, retry_job.get("priority", 5))
        else:
            logger.error(
                "exhausted_retries_sent_to_dlq",
                job_id=job.get("job_id", "?"), model=model, attempts=retry_count + 1, error=str(error),
            )
            await self._dlq.push(job)
            
            # Persist a failed result so the job can eventually reach 'done' or 'completed_with_errors'
            from db.postgres import insert_result, insert_score
            import uuid as _uuid
            
            job_id_str = job.get("job_id", "")
            try:
                job_uuid = _uuid.UUID(job_id_str)
                result_id = _uuid.uuid4()
                # Insert result with error message
                await insert_result(
                    result_id=result_id,
                    job_id=job_uuid,
                    model=model,
                    response=f"[Worker Failed] {str(error)}",
                    latency_ms=None,
                    tokens_used=None,
                    retry_count=retry_count + 1,
                )
                # Insert null score so the join in _check_job_completion counts it
                score_id = _uuid.uuid4()
                await insert_score(
                    score_id=score_id,
                    result_id=result_id,
                    model=model,
                    accuracy=None,
                    relevance=None,
                    coherence=None,
                    safety=None,
                    conciseness=None,
                )
                # Trigger completion check
                await self._check_job_completion(job_uuid, job.get("models", []))
            except Exception as e:
                logger.error("failed_to_persist_dlq_result", job_id=job_id_str, error=str(e))
