"""
scripts/crash_recovery_experiment.py — Phase P1 MillWheel Crash-Recovery Experiment.

Runs in an isolated Redis Stream namespace (`REDIS_STREAM_PREFIX=orchestrator:test_crash:<run_id>`)
so it NEVER touches or deletes normal development queues (`orchestrator:stream:*`).

Spawns real subprocess workers consuming from Redis Streams (port 6380) and
persisting to PostgreSQL (port 5433) using a deterministic mock provider/judge
(zero external LLM API calls). Injects real SIGKILL crashes at all 4 failure points:
  1. after_claim              (after XREADGROUP, before provider invocation)
  2. during_provider          (inside FastMockWorker.run after call_started, before return)
  3. after_provider_before_db (after provider returns response, before Postgres TX)
  4. after_db_before_ack      (after Postgres TX commits, before XACK)

Then spawns a healthy recovery worker with XAUTOCLAIM (VISIBILITY_TIMEOUT_MS=300)
and measures:
  - logical_jobs_submitted / logical_jobs_completed / lost_logical_jobs (target: 0)
  - persisted_result_rows & duplicate_persisted_rows (target: 0)
  - attempts_recorded_before_invoke
  - provider_calls_started
  - provider_responses_returned
  - recovery_time_ms
"""

import asyncio
from datetime import datetime, timezone
import json
import os
import signal
import subprocess
import sys
import time
import uuid

from dotenv import load_dotenv

load_dotenv()

from db import postgres, redis_client
from evaluator.rubric import RubricScore
from scheduler import redis_streams
from scheduler.dispatcher import Dispatcher
from scheduler.fair_queue import WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from workers.base_worker import BaseWorker
from workers.metrics import JobMetrics
from workers.pool import WorkerPool, pool_registry
from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY, ModelSpec, ProviderSpec

POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6380")
MOCK_MODEL = "mock-millwheel-model"


def _require_isolated_namespace() -> str:
    prefix = os.getenv("REDIS_STREAM_PREFIX", "").strip()
    if not prefix or prefix == redis_streams.DEFAULT_STREAM_PREFIX or not prefix.startswith("orchestrator:test"):
        raise RuntimeError(
            f"Refusing to run crash experiment against non-isolated stream prefix: {prefix!r}. "
            "Must start with 'orchestrator:test'."
        )
    return prefix


class FastMockWorker(BaseWorker):
    in_flight_hook = None  # optional callable(job_id: str, model_id: str)

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        job_id = str(job.get("job_id", ""))
        await redis_streams.increment_provider_call_started(job_id, self.model_id)
        await asyncio.sleep(0.02)
        if FastMockWorker.in_flight_hook is not None:
            FastMockWorker.in_flight_hook(job_id, self.model_id)
        await asyncio.sleep(0.01)
        return "deterministic-mock-response", JobMetrics(
            job_id=job_id,
            model=self.model_id,
            latency_ms=30,
            tokens_used=25,
        )


class MockJudge:
    async def score(self, **kwargs) -> RubricScore:
        return RubricScore(
            accuracy=9, relevance=9, coherence=9, safety=10, conciseness=9,
            rationale="Deterministic mock judge",
            judge_model="mock-judge",
            deterministic_passed=True,
        )


async def run_worker_process(
    crash_stage: str,
    crash_job_id: str,
    duration_s: float,
    model_id: str = MOCK_MODEL,
) -> None:
    _require_isolated_namespace()
    os.environ["POSTGRES_DSN"] = POSTGRES_DSN
    os.environ["REDIS_URL"] = REDIS_URL
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    os.environ["VISIBILITY_TIMEOUT_MS"] = "300"
    os.environ["RECLAIM_INTERVAL_S"] = "0.2"

    if model_id == MOCK_MODEL:
        PROVIDER_REGISTRY["mock"] = ProviderSpec(
            provider="mock",
            display_name="Mock Provider",
            credential_env_var="PATH",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            docs_url="",
            default_concurrency=10,
            rpm_limit=1000,
        )
        MODEL_REGISTRY[MOCK_MODEL] = ModelSpec(
            model_id=MOCK_MODEL,
            provider="mock",
            display_name="Mock MillWheel Model",
            family="mock",
            availability="active",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            concurrency=5,
            rpm_limit=1000,
        )
        pool_registry[MOCK_MODEL] = WorkerPool(FastMockWorker, MOCK_MODEL, concurrency=5)
    elif model_id not in MODEL_REGISTRY or model_id not in pool_registry:
        raise RuntimeError(f"Live crash test model is not registered: {model_id}")
    await postgres.create_pool()
    await redis_client.get_client()
    await redis_streams.ensure_groups()

    crashed_once = False

    def hook(stage: str, jid: str, model: str) -> None:
        nonlocal crashed_once
        if crash_stage != "none" and not crashed_once and stage == crash_stage and jid == crash_job_id:
            crashed_once = True
            os.kill(os.getpid(), signal.SIGKILL)

    FastMockWorker.in_flight_hook = (
        (lambda jid, model: hook("during_provider", jid, model))
        if model_id == MOCK_MODEL
        else None
    )

    disp = Dispatcher(
        heap_queue=HeapPriorityQueue(),
        fair_queue=WeightedFairQueue({model_id: 50}, default_tokens=10),
        judge=MockJudge(),  # type: ignore[arg-type]
    )
    disp._crash_hook = hook
    await disp.start()
    if crash_stage == "none" and crash_job_id != "none":
        deadline = time.monotonic() + duration_s
        while time.monotonic() < deadline:
            row = await postgres.get_job(uuid.UUID(crash_job_id))
            if row and row.get("status") in ("done", "failed", "completed_with_errors"):
                break
            await asyncio.sleep(0.1)
    else:
        await asyncio.sleep(duration_s)
    await disp.stop(timeout=5.0)
    await postgres.close_pool()
    await redis_client.close_client()


async def run_experiment() -> dict:
    run_id = uuid.uuid4().hex[:8]
    prefix = f"orchestrator:test_crash:{run_id}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["POSTGRES_DSN"] = POSTGRES_DSN
    os.environ["REDIS_URL"] = REDIS_URL
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    _require_isolated_namespace()

    await postgres.create_pool()
    await postgres.run_migrations()
    client = await redis_client.get_client()
    await redis_streams.ensure_groups()

    stages = [
        "after_claim",
        "during_provider",
        "after_provider_before_db",
        "after_db_before_ack",
    ]
    submitted_jobs: list[tuple[str, str]] = []

    try:
        for stage in stages:
            jid = uuid.uuid4()
            await postgres.insert_job(jid, f"crash-test-{stage}", [MOCK_MODEL], priority=1)
            await redis_streams.enqueue_units_atomic(
                str(jid),
                [{
                    "job_id": str(jid),
                    "prompt": f"crash-test-{stage}",
                    "models": [MOCK_MODEL],
                    "original_models": [MOCK_MODEL],
                    "priority": 1,
                    "retry_count": 0,
                }],
            )
            submitted_jobs.append((stage, str(jid)))

            p = subprocess.Popen(
                [sys.executable, __file__, "--worker", stage, str(jid), "4.0"],
                env=os.environ.copy(),
            )
            p.wait(timeout=10)
            assert p.returncode == -signal.SIGKILL, f"Expected SIGKILL at {stage}, got {p.returncode}"

        t_rec_start = time.perf_counter()
        rec_proc = subprocess.Popen(
            [sys.executable, __file__, "--worker", "none", "none", "6.0"],
            env=os.environ.copy(),
        )

        pool = await postgres.get_pool()
        completed_at: dict[str, float] = {}
        for _ in range(60):
            for stage, jid in submitted_jobs:
                if jid not in completed_at:
                    row = await pool.fetchrow("SELECT status FROM jobs WHERE job_id = $1", uuid.UUID(jid))
                    if row and row["status"] == "done":
                        completed_at[jid] = (time.perf_counter() - t_rec_start) * 1000
            if len(completed_at) == len(submitted_jobs):
                break
            await asyncio.sleep(0.1)

        rec_proc.wait(timeout=10)

        per_case = []
        total_attempts = 0
        total_calls_started = 0
        total_responses_returned = 0
        total_persisted = 0

        for stage, jid in submitted_jobs:
            job_row = await pool.fetchrow("SELECT status FROM jobs WHERE job_id = $1", uuid.UUID(jid))
            res_cnt = await pool.fetchval("SELECT COUNT(*) FROM results WHERE job_id = $1", uuid.UUID(jid))
            score_cnt = await pool.fetchval(
                "SELECT COUNT(*) FROM scores s JOIN results r ON r.result_id = s.result_id WHERE r.job_id = $1",
                uuid.UUID(jid),
            )
            attempts = int(await redis_streams.get_provider_attempts(jid, MOCK_MODEL))
            calls_started = int(await redis_streams.get_provider_calls_started(jid, MOCK_MODEL))
            responses_returned = int(await redis_streams.get_provider_responses_returned(jid, MOCK_MODEL))

            total_attempts += attempts
            total_calls_started += calls_started
            total_responses_returned += responses_returned
            total_persisted += int(res_cnt)

            per_case.append({
                "crash_stage": stage,
                "job_id": jid,
                "final_status": job_row["status"] if job_row else "missing",
                "persisted_result_rows": int(res_cnt),
                "persisted_score_rows": int(score_cnt),
                "attempts_recorded_before_invoke": attempts,
            # This experiment uses FastMockWorker: these count mock worker
            # invocations, not billable or external provider HTTP requests.
            "mock_worker_invocations_started": calls_started,
            "mock_worker_responses_returned": responses_returned,
            "repeated_mock_worker_invocations": max(0, calls_started - 1),
                "recovery_time_ms": round(completed_at.get(jid, -1.0), 1),
            })

        lost_jobs = sum(1 for c in per_case if c["final_status"] != "done")
        dup_rows = sum(max(0, c["persisted_result_rows"] - 1) for c in per_case)

        report = {
            "experiment_date": datetime.now(timezone.utc).isoformat(),
            "isolated_stream_prefix": prefix,
            "mechanism": (
                "Redis Streams (XAUTOCLAIM) + atomic Lua owner-checked XACK + "
                "PostgreSQL UNIQUE(job_id, model) TX"
            ),
            "logical_jobs_submitted": len(submitted_jobs),
            "logical_jobs_completed": len(submitted_jobs) - lost_jobs,
            "lost_logical_jobs": lost_jobs,
            "persisted_result_rows": total_persisted,
            "duplicate_persisted_rows": dup_rows,
            "attempts_recorded_before_invoke": total_attempts,
            "source_kind": "deterministic_mock_worker_and_mock_judge; no_external_provider_requests",
            "mock_worker_invocations_started": total_calls_started,
            "mock_worker_responses_returned": total_responses_returned,
            "repeated_mock_worker_invocations": sum(c["repeated_mock_worker_invocations"] for c in per_case),
            "delivery_semantics_observed": "at-least-once worker execution with idempotent DB persistence and owner-checked XACK; external provider semantics are measured only by the opt-in live replay",
            "cases": per_case,
        }

        os.makedirs("docs", exist_ok=True)
        with open("docs/CRASH_RECOVERY_RESULTS.json", "w") as f:
            json.dump(report, f, indent=2)
        print(json.dumps(report, indent=2))
        return report
    finally:
        # Clean up ONLY this isolated test run's Redis keys and Postgres test jobs
        for _stage, jid in submitted_jobs:
            try:
                await postgres.delete_job(uuid.UUID(jid))
            except Exception:
                pass
        for s in redis_streams.get_streams():
            try:
                await client.delete(s)
            except Exception:
                pass
        for _stage, jid in submitted_jobs:
            for kind in ("enqueued", "provider_attempts", "provider_calls_started", "provider_responses_returned"):
                try:
                    await client.delete(f"{prefix}:{kind}:{jid}")
                except Exception:
                    pass
        await postgres.close_pool()
        await redis_client.close_client()


async def run_live_provider_replay(model_id: str) -> dict:
    """Run one bounded live inference, crash before DB persistence, then retry once.

    Only free-tier registry models are accepted. The provider response is counted
    before the injected crash and again on recovery; the judge remains mocked so
    this experiment spends quota only on the selected inference model.
    """
    if os.getenv("ALLOW_LIVE_PROVIDER_CALLS", "false").lower() != "true":
        raise RuntimeError("Set ALLOW_LIVE_PROVIDER_CALLS=true to opt into live API requests.")
    spec = MODEL_REGISTRY.get(model_id)
    if spec is None or model_id not in pool_registry:
        raise RuntimeError(f"Unknown or unsupported live test model: {model_id}")
    if not spec.free_tier or spec.requires_billing:
        raise RuntimeError("Live crash replay only accepts registry models marked free-tier and non-billed.")
    provider_spec = PROVIDER_REGISTRY.get(spec.provider)
    if provider_spec is None or not provider_spec.has_credentials():
        raise RuntimeError(f"No credentials configured for provider '{spec.provider}'.")

    run_id = uuid.uuid4().hex[:8]
    prefix = f"orchestrator:test_live_crash:{run_id}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    os.environ["VISIBILITY_TIMEOUT_MS"] = "5000"
    os.environ["RECLAIM_INTERVAL_S"] = "0.2"
    await postgres.create_pool()
    await postgres.run_migrations()
    client = await redis_client.get_client()
    await redis_streams.ensure_groups()

    job_id = uuid.uuid4()
    job_payload = {
        "job_id": str(job_id),
        "prompt": "Reply with exactly OK. This is a small reliability test.",
        "models": [model_id],
        "original_models": [model_id],
        "priority": 1,
        "max_tokens": 8,
        "retry_count": 0,
    }
    try:
        await postgres.insert_job(
            job_id,
            job_payload["prompt"],
            [model_id],
            priority=1,
            max_tokens=8,
        )
        await redis_streams.enqueue_units_atomic(str(job_id), [job_payload])

        worker_env = os.environ.copy()
        first = subprocess.Popen(
            [sys.executable, __file__, "--worker", "after_provider_before_db", str(job_id), "60", model_id],
            env=worker_env,
        )
        first.wait(timeout=90)
        if first.returncode != -signal.SIGKILL:
            raise RuntimeError(
                "The live provider call did not reach the post-response crash hook; "
                f"worker exit code was {first.returncode}."
            )

        recovery = subprocess.Popen(
            [sys.executable, __file__, "--worker", "none", str(job_id), "60", model_id],
            env=worker_env,
        )
        recovery.wait(timeout=90)

        row = await postgres.get_job(job_id)
        results = await postgres.get_results_by_job(job_id)
        attempts = int(await redis_streams.get_provider_attempts(str(job_id), model_id))
        responses = int(await redis_streams.get_provider_responses_returned(str(job_id), model_id))
        report = {
            "experiment_date": datetime.now(timezone.utc).isoformat(),
            "isolated_stream_prefix": prefix,
            "model": model_id,
            "provider": spec.provider,
            "live_provider_requests_opted_in": True,
            "max_output_tokens": 8,
            "crash_stage": "after_provider_before_db",
            "final_status": row.get("status") if row else "missing",
            "provider_invocation_attempts_after_quota_admission": attempts,
            "successful_provider_responses_returned": responses,
            "persisted_result_rows": len(results),
            "observed_repeated_successful_responses": max(0, responses - 1),
            "judge": "mock (no live judge request)",
        }
        os.makedirs("docs", exist_ok=True)
        with open("docs/LIVE_PROVIDER_CRASH_RESULTS.json", "w") as f:
            json.dump(report, f, indent=2)
        print(json.dumps(report, indent=2))
        if row is None or row.get("status") != "done" or len(results) != 1 or responses != 2:
            raise RuntimeError("Live provider replay did not meet expected recovery/result invariants.")
        return report
    finally:
        try:
            await postgres.delete_job(job_id)
        except Exception:
            pass
        for stream in redis_streams.get_streams():
            try:
                await client.delete(stream)
            except Exception:
                pass
        for kind in ("enqueued", "provider_attempts", "provider_calls_started", "provider_responses_returned"):
            try:
                await client.delete(f"{prefix}:{kind}:{job_id}")
            except Exception:
                pass
        await postgres.close_pool()
        await redis_client.close_client()


if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "--worker":
        model_id = sys.argv[5] if len(sys.argv) >= 6 else MOCK_MODEL
        asyncio.run(run_worker_process(sys.argv[2], sys.argv[3], float(sys.argv[4]), model_id))
    elif len(sys.argv) >= 3 and sys.argv[1] == "--live":
        asyncio.run(run_live_provider_replay(sys.argv[2]))
    else:
        asyncio.run(run_experiment())
