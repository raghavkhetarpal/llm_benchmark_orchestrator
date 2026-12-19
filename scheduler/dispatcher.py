"""
scheduler/dispatcher.py — Central Dispatcher for ModelBench.

Supports both in-process HeapPriorityQueue and durable Redis Streams.
Coordinates quota checking, weighted fair queuing, semaphore-bounded
worker execution, LLM-as-a-judge evaluation, regression alerting,
live lifecycle event emission, and DLQ handling.
"""

import asyncio
from collections import deque
import copy
from datetime import datetime, timezone
import json
import os
import random
import time
from typing import Any, Optional
import uuid

import structlog

from db import postgres, redis_client, timescale
from evaluator.judge import LLMJudge
from evaluator.regression import RegressionDetector
from scheduler import redis_streams
from scheduler.fair_queue import DeficitRoundRobinScheduler, WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.quota_manager import estimate_token_reservation, quota_manager
from scheduler.retry import DeadLetterQueue, ExponentialBackoff
from workers.base_worker import WorkerError
from workers.metrics import JobMetrics
from workers.pool import pool_registry
from workers.registry import get_model

logger = structlog.get_logger(__name__)

EVENTS_REDIS_KEY = "orchestrator:events"
_local_events: deque[dict[str, Any]] = deque(maxlen=100)


async def emit_lifecycle_event(
    stage: str,
    job_id: str,
    model: Optional[str] = None,
    detail: str = "",
) -> None:
    """Record a real backend job lifecycle event for the Live Monitor feed."""
    evt = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "job_id": job_id,
        "model": model,
        "detail": detail[:200],
    }
    _local_events.appendleft(evt)
    try:
        client = await redis_client.get_client()
        await client.lpush(EVENTS_REDIS_KEY, json.dumps(evt))
        await client.ltrim(EVENTS_REDIS_KEY, 0, 99)
    except Exception:
        pass


async def get_recent_events(limit: int = 30) -> list[dict[str, Any]]:
    try:
        client = await redis_client.get_client()
        raw = await client.lrange(EVENTS_REDIS_KEY, 0, limit - 1)
        if raw:
            return [json.loads(x) for x in raw]
    except Exception:
        pass
    return list(_local_events)[:limit]


class Dispatcher:
    """Pulls jobs from HeapPriorityQueue or Redis Streams and dispatches per-model tasks."""

    def __init__(
        self,
        heap_queue: HeapPriorityQueue,
        fair_queue: WeightedFairQueue,
        judge: Optional[LLMJudge] = None,
        regression_detector: Optional[RegressionDetector] = None,
        backoff: Optional[ExponentialBackoff] = None,
        dlq: Optional[DeadLetterQueue] = None,
    ) -> None:
        self._heap = heap_queue
        self._fair = fair_queue
        self._judge = judge or LLMJudge()
        self._regression = regression_detector or RegressionDetector()
        self._backoff = backoff or ExponentialBackoff()
        self._dlq = dlq or DeadLetterQueue()

        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._in_flight: set[asyncio.Task] = set()
        self._last_refill: float = time.monotonic()
        self._last_reclaim: float = time.monotonic()
        self._last_outbox_relay: float = time.monotonic()
        self._reclaim_interval_s: float = float(os.getenv("RECLAIM_INTERVAL_S", "15.0"))
        self._outbox_relay_interval_s: float = float(os.getenv("OUTBOX_RELAY_INTERVAL_S", "5.0"))
        self._max_in_flight: int = int(os.getenv("MAX_IN_FLIGHT_TASKS", "32"))
        self._scheduling_policy: str = os.getenv("SCHEDULING_POLICY", "drr").strip().lower()
        self._drr = DeficitRoundRobinScheduler(default_quantum=4.0, max_deficit=16.0)
        self._consumer = redis_streams.default_consumer_name()
        self._backend = os.getenv("JOB_QUEUE_BACKEND", "redis_streams").strip().lower()
        self._crash_hook = None  # Optional async/sync hook(stage, job_id, model) for crash testing

    @property
    def dlq(self) -> DeadLetterQueue:
        return self._dlq

    async def start(self) -> None:
        if self._running:
            return
        if self._backend == "redis_streams":
            await redis_streams.ensure_groups()
        self._running = True
        self._task = asyncio.create_task(self._dispatch_loop())
        logger.info("dispatcher_started", backend=self._backend, consumer=self._consumer)

    async def stop(self, timeout: float = 15.0) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=timeout)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._task = None

        if self._in_flight:
            done, pending = await asyncio.wait(self._in_flight, timeout=timeout)
            for t in pending:
                t.cancel()

    def _maybe_crash(self, stage: str, job_id: str, model: str = "") -> None:
        if self._crash_hook is not None:
            self._crash_hook(stage, job_id, model)

    async def _requeue(self, job: dict[str, Any]) -> None:
        if self._backend == "redis_streams":
            await redis_streams.enqueue_job(job)
            return
        self._heap.push(job, job.get("priority", 5))

    async def _dispatch_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self._running:
            try:
                now = time.monotonic()
                if now - self._last_refill >= 1.0:
                    self._fair.refill()
                    self._last_refill = now

                if self._backend == "redis_streams":
                    if now - self._last_outbox_relay >= self._outbox_relay_interval_s:
                        self._last_outbox_relay = now
                        await self._relay_outbox_once()

                    # Enforce bounded admission BEFORE reclaiming stale messages
                    available_slots = self._max_in_flight - len(self._in_flight) - self._drr.total_queued()
                    if available_slots > 0 and (now - self._last_reclaim >= self._reclaim_interval_s):
                        self._last_reclaim = now
                        stale = await redis_streams.reclaim_stale_jobs(
                            self._consumer,
                            count=min(5, available_slots),
                        )
                        for stream, msg_id, stale_job in stale:
                            self._admit_stream_unit(stream, msg_id, stale_job)
                        available_slots = self._max_in_flight - len(self._in_flight) - self._drr.total_queued()

                    if available_slots > 0:
                        lane_policy = "strict_priority" if self._scheduling_policy == "strict_priority" else "wrr"
                        block_ms = 5 if self._drr.total_queued() > 0 else 50
                        item = await redis_streams.read_next_job(
                            self._consumer,
                            block_ms=block_ms,
                            policy=lane_policy,
                        )
                        if item is not None:
                            stream, msg_id, job = item
                            self._admit_stream_unit(stream, msg_id, job)

                    dispatched_any = self._drain_drr_buffer()
                    if not dispatched_any and self._drr.total_queued() == 0 and available_slots <= 0:
                        await asyncio.sleep(0.05)
                    elif not dispatched_any and self._drr.total_queued() == 0:
                        await asyncio.sleep(0.02)
                else:
                    try:
                        job = await loop.run_in_executor(
                            None, lambda: self._heap.pop(timeout=0.05)
                        )
                    except IndexError:
                        await asyncio.sleep(0.05)
                        continue
                    await self._launch_job(job)

            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.error("unexpected_error_in_dispatch_loop", error=str(exc))
                await asyncio.sleep(0.2)

    def _admit_stream_unit(self, stream: str, msg_id: str, job: dict[str, Any]) -> None:
        if self._scheduling_policy in ("strict_priority", "wrr_fifo"):
            if len(self._in_flight) >= self._max_in_flight:
                return
            task = asyncio.create_task(self._process_stream_unit(stream, msg_id, job))
            self._in_flight.add(task)
            task.add_done_callback(self._in_flight.discard)
            return
        models = job.get("models") or ["default"]
        model_key = str(models[0])
        cost = max(1.0, min(8.0, float(job.get("max_tokens", 1024) or 1024) / 256.0))
        self._drr.enqueue(model_key, {"stream": stream, "msg_id": msg_id, "job": job}, cost=cost)

    def _drain_drr_buffer(self) -> bool:
        dispatched = False
        while len(self._in_flight) < self._max_in_flight and self._drr.total_queued() > 0:
            res = self._drr.dequeue_next()
            if res is None:
                break
            _key, payload, _cost = res
            task = asyncio.create_task(
                self._process_stream_unit(payload["stream"], payload["msg_id"], payload["job"])
            )
            self._in_flight.add(task)
            task.add_done_callback(self._in_flight.discard)
            dispatched = True
        return dispatched

    async def _relay_outbox_once(self) -> None:
        try:
            pending = await postgres.get_pending_outbox(limit=20)
            for row in pending:
                jid = row["job_id"]
                payload = row["payload"]
                models = list(payload.get("models") or [])
                original_models = list(payload.get("original_models") or models)
                units = []
                for m in models:
                    u = copy.deepcopy(payload)
                    u["models"] = [m]
                    u["original_models"] = original_models
                    units.append(u)
                try:
                    await redis_streams.enqueue_units_atomic(str(jid), units)
                    await postgres.mark_outbox_dispatched(jid)
                except Exception as exc:
                    await postgres.record_outbox_error(jid, str(exc))
        except Exception:
            pass

    async def _claim_heartbeat_loop(self, stream: str, msg_id: str) -> None:
        vis_ms = int(os.getenv("VISIBILITY_TIMEOUT_MS", "60000"))
        interval_s = max(0.04, vis_ms / 3000.0)
        while True:
            await asyncio.sleep(interval_s)
            still_owned = await redis_streams.renew_claim_if_owner(stream, msg_id, self._consumer)
            if not still_owned:
                break

    async def _process_stream_unit(
        self,
        stream: str,
        msg_id: str,
        job: dict[str, Any],
    ) -> None:
        """
        Execute a claimed Redis Streams message and XACK *only after*
        PostgreSQL persistence (or explicit re-enqueue) completes.
        """
        job_id_str = str(job.get("job_id", ""))
        models = job.get("models", [])
        if not models:
            await redis_streams.ack_job(stream, msg_id)
            return

        self._maybe_crash("after_claim", job_id_str, models[0])

        try:
            db_job = await postgres.get_job(uuid.UUID(job_id_str))
            if db_job and db_job.get("status") == "cancelled":
                await redis_streams.ack_job(stream, msg_id)
                return
        except Exception:
            pass

        await emit_lifecycle_event("Dispatched", job_id_str, detail=f"{len(models)} model(s)")

        hb_task = asyncio.create_task(self._claim_heartbeat_loop(stream, msg_id))
        try:
            if len(models) == 1:
                await self._dispatch_single(job, models[0])
            else:
                await asyncio.gather(*[self._dispatch_single(job, m) for m in models])
        except Exception as exc:
            logger.error(
                "stream_unit_unacked_after_failure",
                stream=stream,
                msg_id=msg_id,
                job_id=job_id_str,
                error=str(exc),
            )
            return
        finally:
            hb_task.cancel()
            try:
                await hb_task
            except asyncio.CancelledError:
                pass

        self._maybe_crash("after_db_before_ack", job_id_str, models[0])
        await redis_streams.ack_if_owner(stream, msg_id, self._consumer)

    async def _launch_job(self, job: dict[str, Any]) -> None:
        job_id_str = str(job.get("job_id", ""))
        models = job.get("models", [])
        if not models:
            return

        # Skip cancelled jobs
        try:
            db_job = await postgres.get_job(uuid.UUID(job_id_str))
            if db_job and db_job.get("status") == "cancelled":
                return
        except Exception:
            pass

        await emit_lifecycle_event("Dispatched", job_id_str, detail=f"{len(models)} model(s)")

        for model in models:
            task = asyncio.create_task(self._dispatch_single(job, model))
            self._in_flight.add(task)
            task.add_done_callback(self._in_flight.discard)

    async def _dispatch_single(self, job: dict[str, Any], model: str) -> None:
        job_id_str = str(job.get("job_id", ""))
        job_uuid = uuid.UUID(job_id_str)
        expected_models = job.get("original_models") or job.get("models", [model])

        # 1. Idempotency guard (let DB failures propagate so stream message stays pending)
        pool_pg = await postgres.get_pool()
        existing = await pool_pg.fetchrow(
            "SELECT 1 FROM results WHERE job_id = $1 AND model = $2",
            job_uuid,
            model,
        )
        if existing is not None:
            await self._check_job_completion(job_uuid, expected_models, job.get("experiment_id"))
            return

        if model not in pool_registry:
            await self._handle_terminal_failure(
                job, model, expected_models,
                WorkerError(f"Model '{model}' is not registered.", model=model, job_id=job_id_str, is_retryable=False, status_code=404, error_kind="invalid_model"),
            )
            return

        # 2. Fair-queue & global Redis-backed quota check
        if not self._fair.can_dispatch(model):
            await asyncio.sleep(0.25 + random.uniform(0.05, 0.2))
            requeue_job = copy.deepcopy(job)
            requeue_job["models"] = [model]
            requeue_job["original_models"] = expected_models
            await self._requeue(requeue_job)
            return

        est_tokens = estimate_token_reservation(
            str(job.get("prompt", "")), int(job.get("max_tokens", 1024) or 1024)
        )
        q_ok, q_reason = await quota_manager.try_acquire_async(model, estimated_tokens=est_tokens)
        if not q_ok:
            if q_reason and q_reason.startswith("daily_quota_exhausted"):
                await self._handle_terminal_failure(
                    job, model, expected_models,
                    WorkerError(q_reason, model=model, job_id=job_id_str, is_retryable=False, error_kind="quota_exhausted"),
                )
                return
            wait_s = 0.75
            if q_reason and q_reason.startswith("cooldown_") and q_reason.endswith("s"):
                try:
                    wait_s = min(max(float(q_reason[len("cooldown_"):-1]), 0.5), 3.0)
                except ValueError:
                    wait_s = 1.0
            await asyncio.sleep(wait_s + random.uniform(0.05, 0.25))
            requeue_job = copy.deepcopy(job)
            requeue_job["models"] = [model]
            requeue_job["original_models"] = expected_models
            await self._requeue(requeue_job)
            return

        self._fair.consume(model)
        worker_pool = pool_registry[model]
        await postgres.update_job_status(job_uuid, "running")

        try:
            await emit_lifecycle_event("Executing", job_id_str, model=model, detail="Calling provider API")
            await redis_streams.increment_provider_attempt(job_id_str, model)
            response_text, metrics = await worker_pool.submit(job)
            await redis_streams.increment_provider_response_returned(job_id_str, model)
            self._maybe_crash("after_provider_before_db", job_id_str, model)
            await quota_manager.record_usage_async(model, metrics.tokens_used, estimated_tokens=est_tokens)

            await self._persist_and_score(
                job=job,
                model=model,
                response_text=response_text,
                metrics=metrics,
                expected_models=expected_models,
            )
        except WorkerError as exc:
            await self._handle_worker_failure(job, model, exc, expected_models)
        except Exception as exc:
            if getattr(exc, "_is_persistence_error", False):
                raise
            w_err = WorkerError(str(exc), model=model, job_id=job_id_str, is_retryable=True)
            await self._handle_worker_failure(job, model, w_err, expected_models)

    async def _persist_and_score(
        self,
        job: dict[str, Any],
        model: str,
        response_text: str,
        metrics: JobMetrics,
        expected_models: list[str],
    ) -> None:
        job_id_str = str(job.get("job_id", ""))
        job_uuid = uuid.UUID(job_id_str)
        result_id = uuid.uuid4()
        spec = get_model(model)
        provider = spec.provider if spec else "unknown"
        category = job.get("category") or "general"

        is_empty_response = not response_text or not response_text.strip()
        if is_empty_response:
            logger.warning("empty_provider_response", job_id=job_id_str, model=model)
            await emit_lifecycle_event("EmptyResponse", job_id_str, model=model, detail="Skipped judge; marked failed")
            rubric_score = None
            error_kind: Optional[str] = "empty_response"
            error_message: Optional[str] = "Provider returned an empty response."
        else:
            error_kind = None
            error_message = None
            await emit_lifecycle_event("Evaluating", job_id_str, model=model, detail="Running LLM-as-a-judge")
            try:
                rubric_score = await self._judge.score(
                    prompt=job.get("prompt", ""),
                    response=response_text,
                    rubric=job.get("rubric"),
                    reference_answer=job.get("reference_answer"),
                    deterministic_check=job.get("deterministic_check"),
                )
            except Exception as exc:
                logger.error("failed_to_score", job_id=job_id_str, model=model, error=str(exc))
                rubric_score = None

        try:
            tx_res = await postgres.persist_result_and_score_tx(
                result_id=result_id,
                job_id=job_uuid,
                model=model,
                response=response_text,
                latency_ms=metrics.latency_ms,
                tokens_used=metrics.tokens_used,
                retry_count=job.get("retry_count", 0),
                provider=provider,
                error_kind=error_kind,
                error_message=error_message,
                served_model=metrics.served_model,
                score_id=uuid.uuid4() if rubric_score is not None else None,
                accuracy=rubric_score.accuracy if rubric_score else None,
                relevance=rubric_score.relevance if rubric_score else None,
                coherence=rubric_score.coherence if rubric_score else None,
                safety=rubric_score.safety if rubric_score else None,
                conciseness=rubric_score.conciseness if rubric_score else None,
                rationale=rubric_score.rationale if rubric_score else None,
                judge_model=rubric_score.judge_model if rubric_score else None,
                deterministic_passed=rubric_score.deterministic_passed if rubric_score else None,
            )
            if not tx_res.get("inserted", False):
                logger.info("fenced_duplicate_write", job_id=job_id_str, model=model)
            await emit_lifecycle_event("Persisted", job_id_str, model=model, detail=f"{metrics.latency_ms}ms")
        except Exception as exc:
            logger.error("failed_to_persist_tx", job_id=job_id_str, model=model, error=str(exc))
            setattr(exc, "_is_persistence_error", True)
            raise

        if metrics.latency_ms is not None:
            try:
                await timescale.insert_latency(job_uuid, model, metrics.latency_ms)
            except Exception as exc:
                logger.warning("failed_to_insert_latency", job_id=job_id_str, model=model, error=str(exc))

        if rubric_score is not None and rubric_score.total is not None:
            try:
                alert = self._regression.check(model, rubric_score.total, category=category)
                self._regression.update(model, rubric_score.total, category=category)
                if alert is not None:
                    await postgres.insert_alert(
                        alert_id=uuid.uuid4(),
                        model=alert["model"],
                        metric=alert["metric"],
                        delta=alert["delta"],
                        window_avg=alert["window_avg"],
                        current_val=alert["current_val"],
                        severity=alert.get("severity", "warning"),
                        category=category,
                        job_id=job_uuid,
                    )
            except Exception as exc:
                logger.warning("regression_check_failed", job_id=job_id_str, model=model, error=str(exc))

        await self._check_job_completion(job_uuid, expected_models, job.get("experiment_id"))

    async def _check_job_completion(
        self,
        job_uuid: uuid.UUID,
        expected_models: list[str],
        experiment_id: Optional[str] = None,
    ) -> None:
        try:
            pool_pg = await postgres.get_pool()
            row = await pool_pg.fetchrow(
                """
                SELECT
                    COUNT(DISTINCT model) AS completed,
                    COUNT(*) FILTER (WHERE error_kind IS NOT NULL OR left(COALESCE(response, ''), 15) = '[Worker Failed]') AS failed_cnt
                FROM results
                WHERE job_id = $1
                """,
                job_uuid,
            )
            completed = int(row["completed"]) if row else 0
            failed_cnt = int(row["failed_cnt"]) if row else 0

            if completed >= len(expected_models):
                if failed_cnt >= len(expected_models):
                    final_status = "failed"
                elif failed_cnt > 0:
                    final_status = "completed_with_errors"
                else:
                    final_status = "done"

                await postgres.update_job_status(job_uuid, final_status)
                await emit_lifecycle_event("Completed", str(job_uuid), detail=f"status={final_status}")
                if experiment_id:
                    await postgres.refresh_experiment_status(uuid.UUID(str(experiment_id)))
        except Exception as exc:
            logger.error("failed_to_check_job_completion", job_id=str(job_uuid), error=str(exc))

    async def _handle_worker_failure(
        self,
        job: dict[str, Any],
        model: str,
        exc: WorkerError,
        expected_models: list[str],
    ) -> None:
        if exc.error_kind in ("rate_limit", "quota_exhausted"):
            await quota_manager.record_rate_limit_async(
                model,
                retry_after_s=exc.retry_after_s,
                is_daily=(exc.error_kind == "quota_exhausted"),
            )

        retry_count = int(job.get("retry_count", 0))
        if exc.error_kind == "rate_limit":
            rate_limit_cap = int(os.getenv("RATE_LIMIT_MAX_RETRIES", "1"))
            can_retry = exc.is_retryable and retry_count < rate_limit_cap and self._backoff.should_retry(retry_count)
        else:
            can_retry = exc.is_retryable and self._backoff.should_retry(retry_count)

        if can_retry:
            delay = self._backoff.next_delay(retry_count, retry_after_s=exc.retry_after_s)
            if exc.error_kind == "rate_limit":
                delay = max(delay, float(exc.retry_after_s or 5.0))
            await emit_lifecycle_event(
                "Retrying",
                str(job.get("job_id", "")),
                model=model,
                detail=f"attempt={retry_count + 1} delay={round(delay, 1)}s ({exc.error_kind})",
            )
            await asyncio.sleep(delay)
            retry_job = copy.deepcopy(job)
            retry_job["models"] = [model]
            retry_job["original_models"] = expected_models
            retry_job["retry_count"] = retry_count + 1
            await self._requeue(retry_job)
            return

        await self._handle_terminal_failure(job, model, expected_models, exc)

    async def _handle_terminal_failure(
        self,
        job: dict[str, Any],
        model: str,
        expected_models: list[str],
        exc: WorkerError,
    ) -> None:
        job_id_str = str(job.get("job_id", ""))
        job_uuid = uuid.UUID(job_id_str)
        spec = get_model(model)
        provider = spec.provider if spec else "unknown"

        dlq_job = copy.deepcopy(job)
        dlq_job["models"] = [model]
        await self._dlq.push(dlq_job, str(exc))
        await emit_lifecycle_event("Failed", job_id_str, model=model, detail=f"{exc.error_kind}: {str(exc)[:100]}")

        try:
            result_id = uuid.uuid4()
            await postgres.persist_result_and_score_tx(
                result_id=result_id,
                job_id=job_uuid,
                model=model,
                response=f"[Worker Failed] {exc}",
                latency_ms=None,
                tokens_used=None,
                retry_count=job.get("retry_count", 0),
                provider=provider,
                error_kind=exc.error_kind,
                error_message=str(exc)[:400],
                score_id=uuid.uuid4(),
            )
        except Exception as db_exc:
            logger.error("failed_to_record_dlq_result", job_id=job_id_str, model=model, error=str(db_exc))
            setattr(db_exc, "_is_persistence_error", True)
            raise

        await self._check_job_completion(job_uuid, expected_models, job.get("experiment_id"))
