"""
scripts/benchmark_systems.py — Real End-to-End Systems & Fairness Benchmark Suite.

Runs the ACTUAL production pipeline:
  postgres.insert_job -> enqueue_job_units -> Redis Streams -> Dispatcher (subprocess workers)
  -> WorkerPool (BenchMockWorker) -> BenchMockJudge -> persist_result_and_score_tx -> ack_if_owner

Uses isolated Redis Stream namespaces (`orchestrator:test_e2e_*`) and cleans up
all synthetic benchmark jobs/keys afterward (zero live LLM API calls).
Saves raw JSON results to docs/BENCHMARK_SYSTEMS_RESULTS.json.
"""

import asyncio
from datetime import datetime, timezone
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import time
import uuid

from db import postgres, redis_client
from evaluator.rubric import RubricScore
from scheduler import redis_streams
from scheduler.dispatcher import Dispatcher
from scheduler.fair_queue import WeightedFairQueue, jains_fairness_index, max_min_ratio
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.queue_backend import enqueue_job_units
from scheduler.quota_manager import quota_manager
from scheduler.quota_manager import estimate_token_reservation
from workers.base_worker import BaseWorker
from workers.metrics import JobMetrics
from workers.pool import WorkerPool, pool_registry
from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY, ModelSpec, ProviderSpec

POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://user:pass@localhost:5433/orchestrator")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6380")
SLO_MS = 500.0


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    if not 0.0 <= p <= 1.0:
        raise ValueError("p must be between 0 and 1")
    s = sorted(vals)
    if len(s) == 1:
        return round(s[0], 2)
    # Linear interpolation (Hyndman-Fan Type 7 / NumPy default).
    h = (len(s) - 1) * p
    lo = math.floor(h)
    hi = math.ceil(h)
    value = s[lo] + (h - lo) * (s[hi] - s[lo])
    return round(value, 2)


class BenchMockWorker(BaseWorker):
    timings: dict[str, dict[str, float]] = {}

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        jid = str(job.get("job_id", ""))
        started = time.perf_counter()
        if jid in BenchMockWorker.timings:
            BenchMockWorker.timings[jid]["started_at"] = started
        max_tok = int(job.get("max_tokens", 1024) or 1024)
        delay_s = max_tok / 256.0 * 0.005
        await asyncio.sleep(delay_s)
        # Simulate shorter actual output (~50% of max_tokens) to show TPM reservation trade-off
        actual_tok = max(32, (len(str(job.get("prompt", ""))) // 4) + (max_tok // 2))
        return "bench-mock-ok", JobMetrics(
            job_id=jid,
            model=self.model_id,
            latency_ms=int(delay_s * 1000),
            tokens_used=actual_tok,
        )


class BenchMockJudge:
    async def score(self, **kwargs) -> RubricScore:
        return RubricScore(
            accuracy=9, relevance=9, coherence=9, safety=10, conciseness=9,
            rationale="Deterministic benchmark judge",
            judge_model="bench-mock-judge",
            deterministic_passed=True,
        )


def _register_bench_models(rpm_limit: int = 2000) -> None:
    PROVIDER_REGISTRY["bench_e2e"] = ProviderSpec(
        provider="bench_e2e",
        display_name="Bench E2E Provider",
        credential_env_var="PATH",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        docs_url="",
        default_concurrency=16,
        rpm_limit=rpm_limit,
        tpm_limit=10_000_000,
        rpd_limit=100_000,
    )
    for m in ("bench-heavy-70b", "bench-light-8b"):
        MODEL_REGISTRY[m] = ModelSpec(
            model_id=m,
            provider="bench_e2e",
            display_name=m,
            family="bench",
            availability="active",
            free_tier=True,
            requires_billing=False,
            enabled_by_default=True,
            concurrency=8,
            rpm_limit=rpm_limit,
        )
        pool_registry[m] = WorkerPool(BenchMockWorker, m, concurrency=8)


def _unregister_bench_models() -> None:
    PROVIDER_REGISTRY.pop("bench_e2e", None)
    for m in ("bench-heavy-70b", "bench-light-8b"):
        MODEL_REGISTRY.pop(m, None)
        pool_registry.pop(m, None)


async def _cleanup_namespace(prefix: str, job_ids: list[uuid.UUID]) -> None:
    client = await redis_client.get_client()
    for jid in job_ids:
        try:
            await postgres.delete_job(jid)
        except Exception:
            pass
        for kind in ("enqueued", "provider_attempts", "provider_calls_started", "provider_responses_returned"):
            try:
                await client.delete(f"{prefix}:{kind}:{jid}")
            except Exception:
                pass
    for s in (f"{prefix}:high", f"{prefix}:normal", f"{prefix}:low", f"{prefix}:wrr_cursor"):
        try:
            await client.delete(s)
        except Exception:
            pass
    async for k in client.scan_iter(f"{prefix}:quota:*"):
        await client.delete(k)


async def run_worker_subprocess(prefix: str, policy: str, rpm_limit: int, max_in_flight: int, duration_s: float) -> None:
    os.environ["POSTGRES_DSN"] = POSTGRES_DSN
    os.environ["REDIS_URL"] = REDIS_URL
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    os.environ["SCHEDULING_POLICY"] = policy
    os.environ["MAX_IN_FLIGHT_TASKS"] = str(max_in_flight)

    await postgres.create_pool()
    await redis_client.get_client()
    await redis_streams.ensure_groups()
    _register_bench_models(rpm_limit=rpm_limit)

    disp = Dispatcher(
        heap_queue=HeapPriorityQueue(),
        fair_queue=WeightedFairQueue({"bench-heavy-70b": 100, "bench-light-8b": 100}, default_tokens=100),
        judge=BenchMockJudge(),  # type: ignore[arg-type]
    )
    await disp.start()
    await asyncio.sleep(duration_s)
    await disp.stop(timeout=5.0)
    _unregister_bench_models()
    await postgres.close_pool()
    await redis_client.close_client()


async def run_e2e_load_profile(name: str, num_jobs: int, inter_arrival_s: float) -> dict:
    prefix = f"orchestrator:test_e2e_{name}:{uuid.uuid4().hex[:8]}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    os.environ["SCHEDULING_POLICY"] = "drr"
    os.environ["MAX_IN_FLIGHT_TASKS"] = "8"

    await redis_streams.ensure_groups()
    _register_bench_models(rpm_limit=2000)
    BenchMockWorker.timings.clear()

    disp = Dispatcher(
        heap_queue=HeapPriorityQueue(),
        fair_queue=WeightedFairQueue({"bench-light-8b": 100}, default_tokens=100),
        judge=BenchMockJudge(),  # type: ignore[arg-type]
    )
    await disp.start()

    job_ids: list[uuid.UUID] = []
    pool = await postgres.get_pool()
    t0 = time.perf_counter()
    est_tokens_total = 0

    try:
        for i in range(num_jobs):
            jid = uuid.uuid4()
            job_ids.append(jid)
            sub_t = time.perf_counter()
            BenchMockWorker.timings[str(jid)] = {"submitted_at": sub_t}
            prompt = f"e2e-{name}-{i}"
            max_tokens = 1024
            est_tokens_total += estimate_token_reservation(prompt, max_tokens)
            await postgres.insert_job(jid, prompt, ["bench-light-8b"], priority=5, max_tokens=max_tokens)
            await enqueue_job_units(
                HeapPriorityQueue(),
                {
                    "job_id": str(jid),
                    "prompt": prompt,
                    "models": ["bench-light-8b"],
                    "original_models": ["bench-light-8b"],
                    "priority": 5,
                    "max_tokens": 1024,
                    "retry_count": 0,
                },
            )
            if inter_arrival_s > 0:
                await asyncio.sleep(inter_arrival_s)

        completed_at: dict[str, float] = {}
        for _ in range(200):
            rows = await pool.fetch(
                "SELECT job_id, status FROM jobs WHERE job_id = ANY($1::uuid[])",
                job_ids,
            )
            for r in rows:
                jstr = str(r["job_id"])
                if r["status"] == "done" and jstr not in completed_at:
                    completed_at[jstr] = time.perf_counter()
            if len(completed_at) >= num_jobs:
                break
            await asyncio.sleep(0.02)

        wall_s = max(time.perf_counter() - t0, 1e-6)
        queue_ages = []
        e2e_latencies = []
        goodput_cnt = 0
        for jid in job_ids:
            jstr = str(jid)
            info = BenchMockWorker.timings.get(jstr, {})
            sub = info.get("submitted_at")
            sta = info.get("started_at")
            fin = completed_at.get(jstr)
            if sub and sta:
                queue_ages.append((sta - sub) * 1000)
            if sub and fin:
                e2e = (fin - sub) * 1000
                e2e_latencies.append(e2e)
                if e2e <= SLO_MS:
                    goodput_cnt += 1

        actual_tokens = await pool.fetchval(
            "SELECT COALESCE(SUM(tokens_used), 0) FROM results WHERE job_id = ANY($1::uuid[])",
            job_ids,
        )
        return {
            "profile": f"e2e_{name}",
            "num_jobs": num_jobs,
            "completed_persisted": len(completed_at),
            "inter_arrival_ms": round(inter_arrival_s * 1000, 1),
            "slo_ms": SLO_MS,
            "wall_clock_s": round(wall_s, 4),
            "throughput_jobs_per_sec": round(len(completed_at) / wall_s, 2),
            "goodput_jobs_per_sec": round(goodput_cnt / wall_s, 2),
            "goodput_pct": round((goodput_cnt / num_jobs) * 100, 1),
            "queue_age_p50_ms": pct(queue_ages, 0.50),
            "queue_age_p95_ms": pct(queue_ages, 0.95),
            "e2e_p50_ms": pct(e2e_latencies, 0.50),
            "e2e_p95_ms": pct(e2e_latencies, 0.95),
            "e2e_p99_ms": pct(e2e_latencies, 0.99),
            "tpm_estimated_reserved": est_tokens_total,
            "tpm_actual_used": int(actual_tokens),
        }
    finally:
        await disp.stop(timeout=5.0)
        await _cleanup_namespace(prefix, job_ids)
        _unregister_bench_models()


async def run_e2e_quota_pressure_multiprocess() -> dict:
    """
    Exercise 2 SEPARATE OS worker processes sharing Redis-backed QuotaManager
    under rate-limit pressure (rpm_limit=10, 16 concurrent jobs).
    """
    prefix = f"orchestrator:test_e2e_mp_quota:{uuid.uuid4().hex[:8]}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    await redis_streams.ensure_groups()
    _register_bench_models(rpm_limit=10)

    job_ids: list[uuid.UUID] = []
    pool = await postgres.get_pool()
    for i in range(16):
        jid = uuid.uuid4()
        job_ids.append(jid)
        await postgres.insert_job(jid, f"quota-{i}", ["bench-light-8b"], priority=5, max_tokens=256)
        await enqueue_job_units(
            HeapPriorityQueue(),
            {
                "job_id": str(jid),
                "prompt": f"quota-{i}",
                "models": ["bench-light-8b"],
                "original_models": ["bench-light-8b"],
                "priority": 5,
                "max_tokens": 256,
                "retry_count": 0,
            },
        )

    p1 = subprocess.Popen([sys.executable, __file__, "--worker", prefix, "drr", "10", "4", "2.0"])
    p2 = subprocess.Popen([sys.executable, __file__, "--worker", prefix, "drr", "10", "4", "2.0"])
    try:
        p1.wait(timeout=10)
        p2.wait(timeout=10)
        snap = await quota_manager.status_snapshot_async()
        done_cnt = await pool.fetchval(
            "SELECT COUNT(*) FROM jobs WHERE job_id = ANY($1::uuid[]) AND status = 'done'",
            job_ids,
        )
        post_quota_worker_dispatch_attempts = 0
        for jid in job_ids:
            post_quota_worker_dispatch_attempts += int(
                await redis_streams.get_provider_attempts(str(jid), "bench-light-8b")
            )
        quota_reservations = int(snap["bench_e2e"]["rpm_used"])
        return {
            "worker_processes": 2,
            "rpm_limit": 10,
            "submitted_jobs": 16,
            "completed_within_window": int(done_cnt),
            "redis_rpm_used": quota_reservations,
            "post_quota_worker_dispatch_attempts": post_quota_worker_dispatch_attempts,
            "redis_throttles": snap["bench_e2e"]["throttles"],
            "over_budget_worker_dispatch_attempts": max(0, post_quota_worker_dispatch_attempts - 10),
            "dispatches_within_quota_reservations": post_quota_worker_dispatch_attempts <= quota_reservations,
        }
    finally:
        await _cleanup_namespace(prefix, job_ids)
        _unregister_bench_models()


async def run_e2e_fairness_ablation_multiprocess(policy: str, jobs_per_class: int = 100) -> dict:
    """
    Compare 'strict_priority', 'wrr_fifo' (WRR lanes + FIFO buffer), and
    'drr' (WRR lanes + DRR buffer) across 2 SEPARATE OS worker processes.
    `wrr_fifo` vs `drr` isolates DRR's effect under the exact same WRR lane policy.
    """
    prefix = f"orchestrator:test_e2e_mp_fair_{policy}:{uuid.uuid4().hex[:8]}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["JOB_QUEUE_BACKEND"] = "redis_streams"
    await redis_streams.ensure_groups()

    job_ids: list[uuid.UUID] = []
    heavy_ids: set[str] = set()
    light_ids: set[str] = set()
    submitted_at: dict[str, float] = {}
    pool = await postgres.get_pool()

    for i in range(jobs_per_class):
        jid = uuid.uuid4()
        job_ids.append(jid)
        heavy_ids.add(str(jid))
        submitted_at[str(jid)] = time.perf_counter()
        await postgres.insert_job(jid, f"heavy-{i}", ["bench-heavy-70b"], priority=1, max_tokens=2048)
        await enqueue_job_units(
            HeapPriorityQueue(),
            {
                "job_id": str(jid),
                "prompt": f"heavy-{i}",
                "models": ["bench-heavy-70b"],
                "original_models": ["bench-heavy-70b"],
                "priority": 1,
                "max_tokens": 2048,
                "retry_count": 0,
            },
        )
    for i in range(jobs_per_class):
        jid = uuid.uuid4()
        job_ids.append(jid)
        light_ids.add(str(jid))
        submitted_at[str(jid)] = time.perf_counter()
        await postgres.insert_job(jid, f"light-{i}", ["bench-light-8b"], priority=9, max_tokens=256)
        await enqueue_job_units(
            HeapPriorityQueue(),
            {
                "job_id": str(jid),
                "prompt": f"light-{i}",
                "models": ["bench-light-8b"],
                "original_models": ["bench-light-8b"],
                "priority": 9,
                "max_tokens": 256,
                "retry_count": 0,
            },
        )

    submission_start = min(submitted_at.values())
    # Keep both workers alive long enough for every policy to drain the same
    # workload. A fixed 3s window silently measured partial completion for
    # strict priority, making its latency/fairness numbers incomparable.
    p1 = subprocess.Popen([sys.executable, __file__, "--worker", prefix, policy, "2000", "2", "10.0"])
    p2 = subprocess.Popen([sys.executable, __file__, "--worker", prefix, policy, "2000", "2", "10.0"])

    try:
        completed_at: dict[str, float] = {}
        for _ in range(600):
            rows = await pool.fetch(
                "SELECT job_id, status FROM jobs WHERE job_id = ANY($1::uuid[])",
                job_ids,
            )
            for r in rows:
                jstr = str(r["job_id"])
                if r["status"] == "done" and jstr not in completed_at:
                    completed_at[jstr] = time.perf_counter()
            if len(completed_at) >= len(job_ids):
                break
            await asyncio.sleep(0.02)

        p1.wait(timeout=15)
        p2.wait(timeout=15)
        if len(completed_at) != len(job_ids):
            raise RuntimeError(
                f"Fairness trial {policy} completed only {len(completed_at)}/{len(job_ids)} jobs; "
                "refusing to report a partial-completion comparison."
            )
        completion_end = max(completed_at.values(), default=submission_start)
        wall_s = max(completion_end - submission_start, 1e-6)
        heavy_e2e = [(completed_at[j] - submitted_at[j]) * 1000 for j in heavy_ids if j in completed_at]
        light_e2e = [(completed_at[j] - submitted_at[j]) * 1000 for j in light_ids if j in completed_at]
        all_e2e = heavy_e2e + light_e2e

        shares = [
            1000.0 / max(sum(heavy_e2e) / max(len(heavy_e2e), 1), 1.0),
            1000.0 / max(sum(light_e2e) / max(len(light_e2e), 1), 1.0),
        ]
        return {
            "policy": policy,
            "jobs_per_class": jobs_per_class,
            "percentile_method": "linear interpolation (Hyndman-Fan Type 7)",
            "latency_definition": "Per-job time from immediately before PostgreSQL insertion through the first 20ms poll observing status='done'; includes insertion, enqueue, worker startup, and mock execution.",
            "wall_clock_definition": "Earliest job submission timestamp through the last first-observed completion; excludes the fixed worker shutdown wait.",
            "worker_processes": 2,
            "total_jobs": len(job_ids),
            "completed_persisted": len(completed_at),
            "wall_clock_s": round(wall_s, 4),
            "throughput_jobs_per_sec": round(len(completed_at) / wall_s, 2),
            "overall_p50_ms": pct(all_e2e, 0.50),
            "overall_p95_ms": pct(all_e2e, 0.95),
            "light_8b_p50_ms": pct(light_e2e, 0.50),
            "light_8b_p95_ms": pct(light_e2e, 0.95),
            "heavy_70b_p95_ms": pct(heavy_e2e, 0.95),
            "jains_fairness_index": jains_fairness_index(shares),
            "max_min_responsiveness_ratio": max_min_ratio(shares),
        }
    finally:
        await _cleanup_namespace(prefix, job_ids)


async def main():
    os.environ["POSTGRES_DSN"] = POSTGRES_DSN
    os.environ["REDIS_URL"] = REDIS_URL
    await postgres.create_pool()
    await postgres.run_migrations()
    await redis_client.get_client()

    try:
        steady = await run_e2e_load_profile("steady", num_jobs=100, inter_arrival_s=0.025)
        burst = await run_e2e_load_profile("burst", num_jobs=100, inter_arrival_s=0.0)
        quota_mp = await run_e2e_quota_pressure_multiprocess()
        fairness_trials = {}
        fairness_summary = []
        for policy in ("strict_priority", "wrr_fifo", "drr"):
            trials = []
            for trial_no in range(1, 6):
                trial = await run_e2e_fairness_ablation_multiprocess(policy, jobs_per_class=100)
                trial["trial"] = trial_no
                trials.append(trial)
            fairness_trials[policy] = trials
            p95s = [trial["light_8b_p95_ms"] for trial in trials]
            fairness_summary.append({
                "policy": policy,
                "repetitions": len(trials),
                "jobs_per_class": 100,
                "median_light_8b_p95_ms": round(statistics.median(p95s), 2),
                "min_light_8b_p95_ms": min(p95s),
                "max_light_8b_p95_ms": max(p95s),
                "median_jains_fairness_index": round(statistics.median([t["jains_fairness_index"] for t in trials]), 4),
                "median_throughput_jobs_per_sec": round(statistics.median([t["throughput_jobs_per_sec"] for t in trials]), 2),
            })

        report = {
            "benchmark_date": datetime.now(timezone.utc).isoformat(),
            "type": "real_e2e_multiprocess_redis_postgres_mock_provider",
            "environment": {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "cpu_count": os.cpu_count(),
            },
            "goodput_definition": f"End-to-end DB-persisted (status='done') evaluations with latency <= {SLO_MS} ms",
            "tpm_reservation_note": "Heuristic reserves (len(prompt)//4 + max_tokens), which is conservative when actual output < max_tokens.",
            "percentile_method": "Linear interpolation (Hyndman-Fan Type 7).",
            "fairness_repetitions": 5,
            "fairness_jobs_per_class_per_trial": 100,
            "e2e_load_profiles": [steady, burst],
            "e2e_multiprocess_quota_pressure": quota_mp,
            "e2e_multiprocess_fairness_summary": fairness_summary,
            "e2e_multiprocess_fairness_trials": fairness_trials,
        }
        os.makedirs("docs", exist_ok=True)
        with open("docs/BENCHMARK_SYSTEMS_RESULTS.json", "w") as f:
            json.dump(report, f, indent=2)
        print(json.dumps(report, indent=2))
    finally:
        await postgres.close_pool()
        await redis_client.close_client()


if __name__ == "__main__":
    if len(sys.argv) >= 7 and sys.argv[1] == "--worker":
        asyncio.run(
            run_worker_subprocess(
                prefix=sys.argv[2],
                policy=sys.argv[3],
                rpm_limit=int(sys.argv[4]),
                max_in_flight=int(sys.argv[5]),
                duration_s=float(sys.argv[6]),
            )
        )
    else:
        asyncio.run(main())
