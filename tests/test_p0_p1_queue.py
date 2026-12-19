"""
tests/test_p0_p1_queue.py — Focused Phase P0 & P1 tests.

Covers:
- Queue backend boundary & loud HTTP 503 failure
- Atomic multi-model enqueue & idempotent retry
- DB failure before/during persistence (never XACKs, never marks done)
- Successful persistence -> owner-checked XACK
- Stale consumer fencing after XAUTOCLAIM (Lua XPENDING owner check + XACK)
"""

import asyncio
import os
import sys
import types
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from db import redis_client
from evaluator.rubric import RubricScore
from scheduler import redis_streams
from scheduler.dispatcher import Dispatcher
from scheduler.fair_queue import WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.queue_backend import enqueue_job_units, get_queue_backend
from workers.metrics import JobMetrics
from workers.pool import WorkerPool, pool_registry
from workers.base_worker import BaseWorker


class _StubWorker(BaseWorker):
    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        return "stub-ok", JobMetrics(
            job_id=str(job.get("job_id", "")),
            model=self.model_id,
            latency_ms=5,
            tokens_used=10,
        )


class _StubJudge:
    async def score(self, **kwargs) -> RubricScore:
        return RubricScore(
            accuracy=8, relevance=8, coherence=8, safety=10, conciseness=8,
            rationale="stub", judge_model="stub-judge", deterministic_passed=True,
        )


class TestQueuePathClarity:
    def test_get_queue_backend_validation(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        assert get_queue_backend() == "redis_streams"

        monkeypatch.setenv("JOB_QUEUE_BACKEND", "memory")
        assert get_queue_backend() == "memory"

        monkeypatch.setenv("JOB_QUEUE_BACKEND", "invalid_backend")
        with pytest.raises(ValueError):
            get_queue_backend()

    @pytest.mark.asyncio
    async def test_memory_backend_splits_per_model_units(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "memory")
        hq = HeapPriorityQueue()
        await enqueue_job_units(
            hq,
            {
                "job_id": "job-1",
                "prompt": "hello",
                "models": ["m1", "m2"],
                "priority": 2,
            },
        )
        assert hq.size() == 2
        u1 = hq.pop()
        u2 = hq.pop()
        assert [u1["models"], u2["models"]] == [["m1"], ["m2"]]
        assert u1["original_models"] == ["m1", "m2"]
        assert u2["original_models"] == ["m1", "m2"]

    @pytest.mark.asyncio
    async def test_redis_streams_fails_loudly_without_silent_heap_fallback(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        hq = HeapPriorityQueue()
        with patch("scheduler.redis_streams.enqueue_units_atomic", new=AsyncMock(side_effect=ConnectionError("redis down"))):
            with pytest.raises(HTTPException) as exc_info:
                await enqueue_job_units(
                    hq,
                    {
                        "job_id": "job-2",
                        "prompt": "hello",
                        "models": ["m1", "m2"],
                        "priority": 1,
                    },
                )
        assert exc_info.value.status_code == 503
        assert hq.size() == 0


class TestAtomicEnqueueAndIdempotency:
    @pytest.mark.asyncio
    async def test_partial_enqueue_failure_and_idempotent_retry(self, monkeypatch):
        prefix = f"orchestrator:test_enq:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")

        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        job_id = str(uuid.uuid4())
        hq = HeapPriorityQueue()
        job_dict = {
            "job_id": job_id,
            "prompt": "multi-model-atomic",
            "models": ["m1", "m2", "m3"],
            "priority": 1,
        }

        try:
            # Simulate failure during Redis eval (e.g. connection drop before commit)
            with patch.object(client, "eval", new=AsyncMock(side_effect=ConnectionError("mid-enqueue drop"))):
                with pytest.raises(HTTPException) as exc_info:
                    await enqueue_job_units(hq, job_dict)
                assert exc_info.value.status_code == 503

            # Verify zero partial messages were left in Redis Streams
            stats = await redis_streams.stream_depth_stats()
            assert stats["total"] == 0

            # Client retries with same job_id -> all 3 units enqueued atomically
            await enqueue_job_units(hq, job_dict)
            stats_after = await redis_streams.stream_depth_stats()
            assert stats_after["high"] == 3

            # Second retry with same job_id is deduplicated (no duplicate messages)
            await enqueue_job_units(hq, job_dict)
            stats_retry = await redis_streams.stream_depth_stats()
            assert stats_retry["high"] == 3
        finally:
            for s in redis_streams.get_streams():
                await client.delete(s)
            await client.delete(f"{prefix}:enqueued:{job_id}")
            await redis_client.close_client()


class TestPersistenceAndAckGuarantees:
    @pytest.mark.asyncio
    async def test_db_failure_before_persistence_leaves_message_unacked(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        model = "test-persist-model"
        pool_registry[model] = WorkerPool(_StubWorker, model, concurrency=2)
        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({model: 10}, default_tokens=10),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )

        job_id = str(uuid.uuid4())
        job = {"job_id": job_id, "prompt": "p", "models": [model], "original_models": [model], "priority": 1}

        ack_mock = AsyncMock(return_value=True)
        with (
            patch("scheduler.dispatcher.postgres.get_job", new=AsyncMock(return_value={"status": "queued"})),
            patch("scheduler.dispatcher.quota_manager.try_acquire_async", new=AsyncMock(return_value=(True, None))),
            patch("scheduler.dispatcher.postgres.get_pool", new=AsyncMock(side_effect=ConnectionError("pg down"))),
            patch("scheduler.dispatcher.redis_streams.ack_if_owner", new=ack_mock),
        ):
            await disp._process_stream_unit("orchestrator:test:high", "1-0", job)

        ack_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_db_failure_during_persistence_leaves_message_unacked_and_not_done(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        model = "test-persist-model-2"
        pool_registry[model] = WorkerPool(_StubWorker, model, concurrency=2)
        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({model: 10}, default_tokens=10),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )

        job_id = str(uuid.uuid4())
        job = {"job_id": job_id, "prompt": "p", "models": [model], "original_models": [model], "priority": 1}

        fake_pool = MagicMock()
        fake_pool.fetchrow = AsyncMock(return_value=None)
        ack_mock = AsyncMock(return_value=True)
        check_comp_mock = AsyncMock()

        with (
            patch("scheduler.dispatcher.postgres.get_job", new=AsyncMock(return_value={"status": "queued"})),
            patch("scheduler.dispatcher.postgres.get_pool", new=AsyncMock(return_value=fake_pool)),
            patch("scheduler.dispatcher.postgres.update_job_status", new=AsyncMock()),
            patch("scheduler.dispatcher.quota_manager.try_acquire_async", new=AsyncMock(return_value=(True, None))),
            patch("scheduler.dispatcher.quota_manager.record_usage_async", new=AsyncMock()),
            patch("scheduler.dispatcher.redis_streams.increment_provider_attempt", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.redis_streams.increment_provider_response_returned", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.postgres.persist_result_and_score_tx", new=AsyncMock(side_effect=RuntimeError("tx commit failed"))),
            patch.object(disp, "_check_job_completion", new=check_comp_mock),
            patch("scheduler.dispatcher.redis_streams.ack_if_owner", new=ack_mock),
        ):
            await disp._process_stream_unit("orchestrator:test:high", "1-0", job)

        ack_mock.assert_not_awaited()
        check_comp_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_successful_persistence_acknowledges_as_owner(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        model = "test-persist-model-3"
        pool_registry[model] = WorkerPool(_StubWorker, model, concurrency=2)
        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({model: 10}, default_tokens=10),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )

        job_id = str(uuid.uuid4())
        job = {"job_id": job_id, "prompt": "p", "models": [model], "original_models": [model], "priority": 1}

        fake_pool = MagicMock()
        fake_pool.fetchrow = AsyncMock(return_value=None)
        ack_mock = AsyncMock(return_value=True)

        # Stub out timescale in sys.modules if needed or patch directly
        with (
            patch("scheduler.dispatcher.postgres.get_job", new=AsyncMock(return_value={"status": "queued"})),
            patch("scheduler.dispatcher.postgres.get_pool", new=AsyncMock(return_value=fake_pool)),
            patch("scheduler.dispatcher.postgres.update_job_status", new=AsyncMock()),
            patch("scheduler.dispatcher.quota_manager.try_acquire_async", new=AsyncMock(return_value=(True, None))),
            patch("scheduler.dispatcher.quota_manager.record_usage_async", new=AsyncMock()),
            patch("scheduler.dispatcher.redis_streams.increment_provider_attempt", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.redis_streams.increment_provider_response_returned", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.postgres.persist_result_and_score_tx", new=AsyncMock(return_value={"inserted": True, "result_id": uuid.uuid4()})),
            patch("scheduler.dispatcher.timescale.insert_latency", new=AsyncMock()),
            patch("scheduler.dispatcher.postgres.insert_alert", new=AsyncMock()),
            patch.object(disp, "_check_job_completion", new=AsyncMock()),
            patch("scheduler.dispatcher.redis_streams.ack_if_owner", new=ack_mock),
        ):
            await disp._process_stream_unit("orchestrator:test:high", "1-0", job)

        ack_mock.assert_awaited_once_with("orchestrator:test:high", "1-0", disp._consumer)


class TestStaleConsumerFencing:
    @pytest.mark.asyncio
    async def test_stale_consumer_ack_fenced_after_xautoclaim(self, monkeypatch):
        prefix = f"orchestrator:test_fence:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")

        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        job_id = str(uuid.uuid4())
        try:
            await redis_streams.enqueue_units_atomic(
                job_id,
                [{"job_id": job_id, "models": ["m1"], "priority": 1}],
            )

            # Consumer A claims the message
            claimed = await redis_streams.read_next_job("consumer-A", block_ms=50)
            assert claimed is not None
            stream, msg_id, _payload = claimed

            # Wait past visibility timeout so Consumer B reclaims it via XAUTOCLAIM
            await asyncio.sleep(0.08)
            reclaimed = await redis_streams.reclaim_stale_jobs("consumer-B", min_idle_ms=50)
            assert len(reclaimed) == 1
            assert reclaimed[0][1] == msg_id

            # Stale Consumer A wakes up and attempts to XACK -> MUST BE FENCED (returns False)
            acked_by_stale = await redis_streams.ack_if_owner(stream, msg_id, "consumer-A")
            assert acked_by_stale is False

            # Message must still be pending in PEL, owned by consumer-B
            pending_info = await client.xpending(stream, redis_streams.GROUP_NAME)
            assert pending_info["pending"] == 1

            # Current owner Consumer B acknowledges -> succeeds (returns True), PEL clears
            acked_by_owner = await redis_streams.ack_if_owner(stream, msg_id, "consumer-B")
            assert acked_by_owner is True
            pending_after = await client.xpending(stream, redis_streams.GROUP_NAME)
            assert pending_after["pending"] == 0
        finally:
            for s in redis_streams.get_streams():
                await client.delete(s)
            await client.delete(f"{prefix}:enqueued:{job_id}")
            await redis_client.close_client()


class TestSharedQuotaManager:
    @pytest.mark.asyncio
    async def test_redis_quota_enforces_rpm_and_cooldown_atomically(self, monkeypatch):
        from scheduler.quota_manager import QuotaManager, _quota_prefix
        from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY, ModelSpec, ProviderSpec

        prefix = f"orchestrator:test_quota:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()

        PROVIDER_REGISTRY["test_qprov"] = ProviderSpec(
            provider="test_qprov",
            display_name="Test Quota Provider",
            credential_env_var="PATH",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            docs_url="",
            default_concurrency=4,
            rpm_limit=3,
            tpm_limit=10000,
            rpd_limit=100,
        )
        MODEL_REGISTRY["test-qmodel"] = ModelSpec(
            model_id="test-qmodel",
            provider="test_qprov",
            display_name="Test Quota Model",
            family="test",
            availability="active",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            concurrency=4,
            rpm_limit=3,
        )

        qm1 = QuotaManager()
        qm2 = QuotaManager()
        try:
            # Two independent QuotaManager instances (simulating 2 worker processes)
            r1 = await qm1.try_acquire_async("test-qmodel", estimated_tokens=100)
            r2 = await qm2.try_acquire_async("test-qmodel", estimated_tokens=100)
            r3 = await qm1.try_acquire_async("test-qmodel", estimated_tokens=100)
            r4 = await qm2.try_acquire_async("test-qmodel", estimated_tokens=100)

            assert r1[0] is True
            assert r2[0] is True
            assert r3[0] is True
            assert r4 == (False, "rpm_limit")

            snap = await qm1.status_snapshot_async()
            assert snap["test_qprov"]["rpm_used"] == 3
            assert snap["test_qprov"]["throttles"] == 1

            # Cooldown set by worker 2 blocks worker 1
            await qm2.record_rate_limit_async("test-qmodel", retry_after_s=2.0, is_daily=False)
            r5 = await qm1.try_acquire_async("test-qmodel", estimated_tokens=100)
            assert r5[0] is False
            assert r5[1] and r5[1].startswith("cooldown_")
        finally:
            PROVIDER_REGISTRY.pop("test_qprov", None)
            MODEL_REGISTRY.pop("test-qmodel", None)
            pfx = _quota_prefix()
            async for k in client.scan_iter(f"{pfx}:test_qprov:*"):
                await client.delete(k)
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_redis_quota_fails_closed_when_redis_unavailable(self, monkeypatch):
        from scheduler.quota_manager import QuotaManager
        from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY, ModelSpec, ProviderSpec

        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        PROVIDER_REGISTRY["test_fcprov"] = ProviderSpec(
            provider="test_fcprov",
            display_name="FailClosed",
            credential_env_var="PATH",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            docs_url="",
            default_concurrency=2,
            rpm_limit=10,
        )
        MODEL_REGISTRY["test-fcmodel"] = ModelSpec(
            model_id="test-fcmodel",
            provider="test_fcprov",
            display_name="FailClosed",
            family="test",
            availability="active",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            concurrency=2,
            rpm_limit=10,
        )
        qm = QuotaManager()
        try:
            with patch("scheduler.quota_manager.redis_client.get_client", new=AsyncMock(side_effect=ConnectionError("redis down"))):
                ok, reason = await qm.try_acquire_async("test-fcmodel", estimated_tokens=100)
            assert ok is False
            assert reason == "quota_backend_unavailable"
        finally:
            PROVIDER_REGISTRY.pop("test_fcprov", None)
            MODEL_REGISTRY.pop("test-fcmodel", None)


class TestRecoveryCapStarvationAndCompensation:
    @pytest.mark.asyncio
    async def test_reclaim_respects_max_in_flight_limit(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        monkeypatch.setenv("MAX_IN_FLIGHT_TASKS", "2")
        monkeypatch.setenv("RECLAIM_INTERVAL_S", "0.0")

        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({}, default_tokens=2),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )
        # Fill _in_flight to max capacity
        disp._in_flight = {asyncio.create_task(asyncio.sleep(0.2)) for _ in range(2)}
        reclaim_mock = AsyncMock(return_value=[])
        read_mock = AsyncMock(return_value=None)

        disp._running = True
        with (
            patch("scheduler.dispatcher.redis_streams.reclaim_stale_jobs", new=reclaim_mock),
            patch("scheduler.dispatcher.redis_streams.read_next_job", new=read_mock),
        ):
            async def stop_soon():
                await asyncio.sleep(0.08)
                disp._running = False

            await asyncio.gather(disp._dispatch_loop(), stop_soon())

        for t in disp._in_flight:
            t.cancel()
        reclaim_mock.assert_not_awaited()
        read_mock.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_reclaim_count_is_global_across_priority_streams(self, monkeypatch):
        prefix = f"orchestrator:test_reclaim_budget:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        try:
            # Seed each priority stream with a message owned by a dead consumer.
            for priority, job_id in ((1, "reclaim-high"), (5, "reclaim-normal"), (9, "reclaim-low")):
                await redis_streams.enqueue_job({"job_id": job_id, "priority": priority, "models": ["m1"]})
            for stream in redis_streams.get_streams():
                await client.xreadgroup(
                    redis_streams.GROUP_NAME, "worker-dead", {stream: ">"}, count=1
                )

            reclaimed = await redis_streams.reclaim_stale_jobs(
                "worker-live", min_idle_ms=0, count=2
            )
            assert len(reclaimed) <= 2
        finally:
            for stream in redis_streams.get_streams():
                await client.delete(stream)
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_wrr_lane_reading_prevents_low_priority_starvation(self, monkeypatch):
        prefix = f"orchestrator:test_wrr:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        try:
            # Enqueue 10 high-priority and 3 low-priority messages
            for i in range(10):
                await redis_streams.enqueue_job({"job_id": f"h-{i}", "priority": 1, "models": ["m1"]})
            for i in range(3):
                await redis_streams.enqueue_job({"job_id": f"l-{i}", "priority": 9, "models": ["m1"]})

            polled_ids = []
            for _ in range(10):
                res = await redis_streams.read_next_job("wrr-consumer", block_ms=10, policy="wrr")
                assert res is not None
                _stream, _msg_id, payload = res
                polled_ids.append(payload["job_id"])

            # Low-priority jobs must appear within the first 10 WRR polls despite 10 high jobs
            assert any(jid.startswith("l-") for jid in polled_ids)
        finally:
            for s in redis_streams.get_streams():
                await client.delete(s)
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_outbox_preserves_job_on_ambiguous_enqueue_and_relays_idempotently(self, monkeypatch):
        from db import postgres
        from scheduler.queue_backend import relay_pending_outbox

        prefix = f"orchestrator:test_outbox:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
        monkeypatch.setattr(redis_client, "_client", None)
        postgres._pool = None

        await postgres.create_pool()
        await postgres.run_migrations()
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        jid = uuid.uuid4()
        job_dict = {
            "job_id": str(jid),
            "prompt": "outbox ambiguous timeout test",
            "models": ["m1"],
            "original_models": ["m1"],
            "priority": 1,
            "max_tokens": 512,
            "retry_count": 0,
        }
        try:
            await postgres.insert_job_with_outbox(
                job_id=jid,
                prompt="outbox ambiguous timeout test",
                models=["m1"],
                outbox_payload=job_dict,
                priority=1,
                max_tokens=512,
            )
            # Simulate ambiguous outcome: Redis actually accepted the unit,
            # but the API timed out before marking outbox dispatched.
            await enqueue_job_units(HeapPriorityQueue(), job_dict)
            await postgres.record_outbox_error(jid, "TimeoutError: read timed out after XADD")

            db_job = await postgres.get_job(jid)
            assert db_job is not None and db_job["status"] == "queued"
            pending = await postgres.get_pending_outbox(limit=20)
            assert any(str(r["job_id"]) == str(jid) for r in pending)

            # Outbox relay retries -> enqueue_units_atomic deduplicates and marks dispatched
            await relay_pending_outbox(HeapPriorityQueue(), limit=20)
            pending_after = await postgres.get_pending_outbox(limit=20)
            assert not any(str(r["job_id"]) == str(jid) for r in pending_after)
            stats = await redis_streams.stream_depth_stats()
            assert stats["high"] == 1  # No duplicate stream message!
        finally:
            await postgres.delete_job(jid)
            await postgres.close_pool()
            for s in redis_streams.get_streams():
                await client.delete(s)
            await client.delete(f"{prefix}:enqueued:{jid}")
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_claim_heartbeat_prevents_reclaim_during_long_job(self, monkeypatch):
        prefix = f"orchestrator:test_hb:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setenv("VISIBILITY_TIMEOUT_MS", "120")
        monkeypatch.setattr(redis_client, "_client", None)
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({}, default_tokens=2),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )
        disp._consumer = "worker-A"
        job_id = str(uuid.uuid4())
        try:
            await redis_streams.enqueue_units_atomic(
                job_id,
                [{"job_id": job_id, "models": ["m1"], "priority": 1}],
            )
            claimed = await redis_streams.read_next_job("worker-A", block_ms=50)
            assert claimed is not None
            stream, msg_id, _ = claimed

            hb = asyncio.create_task(disp._claim_heartbeat_loop(stream, msg_id))
            try:
                await asyncio.sleep(0.11)
                reclaimed_1 = await redis_streams.reclaim_stale_jobs("worker-B", min_idle_ms=120)
                await asyncio.sleep(0.11)
                reclaimed_2 = await redis_streams.reclaim_stale_jobs("worker-B", min_idle_ms=120)
                assert reclaimed_1 == []
                assert reclaimed_2 == []
            finally:
                hb.cancel()
                try:
                    await hb
                except asyncio.CancelledError:
                    pass
        finally:
            for s in redis_streams.get_streams():
                await client.delete(s)
            await client.delete(f"{prefix}:enqueued:{job_id}")
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_tpm_reservation_scales_with_prompt_and_max_tokens(self, monkeypatch):
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        model = "test-tpm-est-model"
        pool_registry[model] = WorkerPool(_StubWorker, model, concurrency=2)
        disp = Dispatcher(
            heap_queue=HeapPriorityQueue(),
            fair_queue=WeightedFairQueue({model: 10}, default_tokens=10),
            judge=_StubJudge(),  # type: ignore[arg-type]
        )
        fake_pool = MagicMock()
        fake_pool.fetchrow = AsyncMock(return_value=None)
        acquire_mock = AsyncMock(return_value=(True, None))

        job = {
            "job_id": str(uuid.uuid4()),
            "prompt": "x" * 400,  # ~100 tokens
            "models": [model],
            "original_models": [model],
            "max_tokens": 4096,
            "priority": 1,
        }
        with (
            patch("scheduler.dispatcher.postgres.get_pool", new=AsyncMock(return_value=fake_pool)),
            patch("scheduler.dispatcher.postgres.update_job_status", new=AsyncMock()),
            patch("scheduler.dispatcher.quota_manager.try_acquire_async", new=acquire_mock),
            patch("scheduler.dispatcher.quota_manager.record_usage_async", new=AsyncMock()),
            patch("scheduler.dispatcher.redis_streams.increment_provider_attempt", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.redis_streams.increment_provider_response_returned", new=AsyncMock(return_value=1)),
            patch("scheduler.dispatcher.postgres.persist_result_and_score_tx", new=AsyncMock(return_value={"inserted": True, "result_id": uuid.uuid4()})),
            patch("scheduler.dispatcher.timescale.insert_latency", new=AsyncMock()),
            patch.object(disp, "_check_job_completion", new=AsyncMock()),
        ):
            await disp._dispatch_single(job, model)

        acquire_mock.assert_awaited_once()
        assert acquire_mock.call_args.kwargs["estimated_tokens"] >= 4196

    @pytest.mark.asyncio
    async def test_compare_idempotency_key_returns_same_ids_without_duplicate_jobs(self, monkeypatch):
        from api.routes.benchmark import submit_compare
        from api.schemas import CompareRequest
        from db import postgres
        from scheduler.queue_backend import relay_pending_outbox

        prefix = f"orchestrator:test_idem:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
        monkeypatch.setattr(redis_client, "_client", None)
        postgres._pool = None

        await postgres.create_pool()
        await postgres.run_migrations()
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        idem_key = f"idem-{uuid.uuid4().hex[:8]}"
        req = CompareRequest(prompt_a="Prompt A", prompt_b="Prompt B", models=["allam-2-7b"], priority=2)
        hq = HeapPriorityQueue()
        pool = await postgres.get_pool()

        jid_a = None
        jid_b = None
        try:
            # First request: simulate Redis outage on 2nd job enqueue after atomic DB TX
            with patch("api.routes.benchmark.enqueue_job_units", new=AsyncMock(side_effect=[None, HTTPException(status_code=503, detail="redis blip")])):
                with pytest.raises(HTTPException) as exc_info:
                    await submit_compare(req, heap_queue=hq, idempotency_key=idem_key)
                assert exc_info.value.status_code == 503

            # Client retries with the same Idempotency-Key -> returns same IDs, zero duplicate jobs
            resp2 = await submit_compare(req, heap_queue=hq, idempotency_key=idem_key)
            jid_a = uuid.UUID(resp2.job_id_a)
            jid_b = uuid.UUID(resp2.job_id_b)

            cnt = await pool.fetchval("SELECT COUNT(*) FROM jobs WHERE comparison_id = $1", resp2.comparison_id)
            assert int(cnt) == 2

            # Outbox relay delivers the pending job_b cleanly
            await relay_pending_outbox(hq, limit=20)
            pending = await postgres.get_pending_outbox(limit=20)
            assert not any(str(r["job_id"]) in (resp2.job_id_a, resp2.job_id_b) for r in pending)
        finally:
            await pool.execute("DELETE FROM api_idempotency_keys WHERE idempotency_key = $1", idem_key)
            if jid_a:
                await postgres.delete_job(jid_a)
            if jid_b:
                await postgres.delete_job(jid_b)
            await postgres.close_pool()
            for s in redis_streams.get_streams():
                await client.delete(s)
            if jid_a:
                await client.delete(f"{prefix}:enqueued:{jid_a}")
            if jid_b:
                await client.delete(f"{prefix}:enqueued:{jid_b}")
            await redis_client.close_client()

    @pytest.mark.asyncio
    async def test_concurrent_same_key_cross_endpoint_and_payload_mismatch(self, monkeypatch):
        from api.routes.benchmark import submit_compare, submit_job
        from api.schemas import BenchmarkJob, CompareRequest
        from db import postgres

        prefix = f"orchestrator:test_idem_conc:{uuid.uuid4().hex[:8]}"
        monkeypatch.setenv("REDIS_STREAM_PREFIX", prefix)
        monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis_streams")
        monkeypatch.setenv("REDIS_URL", "redis://localhost:6380")
        monkeypatch.setenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
        monkeypatch.setattr(redis_client, "_client", None)
        postgres._pool = None

        await postgres.create_pool()
        await postgres.run_migrations()
        client = await redis_client.get_client()
        await redis_streams.ensure_groups()

        shared_key = f"conc-{uuid.uuid4().hex[:8]}"
        req_cmp = CompareRequest(prompt_a="Prompt A", prompt_b="Prompt B", models=["allam-2-7b"], priority=2)
        req_cmp_diff = CompareRequest(prompt_a="Different A", prompt_b="Prompt B", models=["allam-2-7b"], priority=2)
        req_run = BenchmarkJob(prompt="Single Prompt", models=["allam-2-7b"], priority=2)
        hq = HeapPriorityQueue()
        pool = await postgres.get_pool()

        created_jids: list[uuid.UUID] = []
        try:
            # 1. Two concurrent calls with the exact same key & payload on /benchmark/compare
            r1, r2 = await asyncio.gather(
                submit_compare(req_cmp, heap_queue=hq, idempotency_key=shared_key),
                submit_compare(req_cmp, heap_queue=hq, idempotency_key=shared_key),
            )
            assert r1.comparison_id == r2.comparison_id
            assert r1.job_id_a == r2.job_id_a
            assert r1.job_id_b == r2.job_id_b
            created_jids.extend([uuid.UUID(r1.job_id_a), uuid.UUID(r1.job_id_b)])

            cnt = await pool.fetchval("SELECT COUNT(*) FROM jobs WHERE comparison_id = $1", r1.comparison_id)
            assert int(cnt) == 2

            # 2. Reusing the same key on a DIFFERENT endpoint (/benchmark/run) succeeds independently
            run_resp = await submit_job(req_run, heap_queue=hq, idempotency_key=shared_key)
            assert run_resp.job_id not in (r1.job_id_a, r1.job_id_b)
            created_jids.append(uuid.UUID(run_resp.job_id))

            # 3. Reusing the same key on the SAME endpoint (/benchmark/compare) with a DIFFERENT payload -> 409
            with pytest.raises(HTTPException) as exc_info:
                await submit_compare(req_cmp_diff, heap_queue=hq, idempotency_key=shared_key)
            assert exc_info.value.status_code == 409

            # 4. Legacy empty request_hash row -> also rejected with 409 (never replays unverified payload)
            await pool.execute(
                "UPDATE api_idempotency_keys SET request_hash = '' WHERE idempotency_key = $1 AND endpoint = '/benchmark/compare'",
                shared_key,
            )
            with pytest.raises(HTTPException) as exc_legacy:
                await submit_compare(req_cmp, heap_queue=hq, idempotency_key=shared_key)
            assert exc_legacy.value.status_code == 409
        finally:
            await pool.execute("DELETE FROM api_idempotency_keys WHERE idempotency_key = $1", shared_key)
            for jid in created_jids:
                await postgres.delete_job(jid)
                await client.delete(f"{prefix}:enqueued:{jid}")
            await postgres.close_pool()
            for s in redis_streams.get_streams():
                await client.delete(s)
            await redis_client.close_client()
