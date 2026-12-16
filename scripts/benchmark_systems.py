"""
scripts/benchmark_systems.py — Reproducible Systems & Fairness Benchmark Suite.

Uses deterministic mock workers and isolated Redis namespaces (zero external LLM calls).
Saves raw JSON results to docs/BENCHMARK_SYSTEMS_RESULTS.json.

Scenarios:
1. Steady vs Burst Load (throughput, goodput <= SLO_MS, queue age, p50/p95/p99, utilization)
2. Multi-Worker Shared Redis Quota Throttling & Retry-After Cooldown
3. Mixed-Size Fairness Comparison: FIFO vs Priority vs Deficit Round Robin (DRR)
"""

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import os
import platform
import time
import uuid

from db import redis_client
from scheduler.fair_queue import DeficitRoundRobinScheduler, jains_fairness_index, max_min_ratio
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.quota_manager import QuotaManager, _quota_prefix
from workers.registry import MODEL_REGISTRY, PROVIDER_REGISTRY, ModelSpec, ProviderSpec

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6380")
SLO_MS = 500.0


def pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, int(len(s) * p))
    return round(s[idx], 2)


async def run_load_profile(name: str, num_jobs: int, concurrency: int, inter_arrival_s: float, service_s: float) -> dict:
    sem = asyncio.Semaphore(concurrency)
    active = 0
    max_active = 0
    queue_ages: list[float] = []
    e2e_latencies: list[float] = []
    goodput_count = 0

    t_start = time.perf_counter()

    async def worker_task(submitted_at: float):
        nonlocal active, max_active, goodput_count
        async with sem:
            active += 1
            max_active = max(max_active, active)
            queue_ages.append((time.perf_counter() - submitted_at) * 1000)
            await asyncio.sleep(service_s)
            e2e = (time.perf_counter() - submitted_at) * 1000
            e2e_latencies.append(e2e)
            if e2e <= SLO_MS:
                goodput_count += 1
            active -= 1

    tasks = []
    for _ in range(num_jobs):
        tasks.append(asyncio.create_task(worker_task(time.perf_counter())))
        if inter_arrival_s > 0:
            await asyncio.sleep(inter_arrival_s)

    await asyncio.gather(*tasks)
    wall_s = max(time.perf_counter() - t_start, 1e-6)

    return {
        "profile": name,
        "num_jobs": num_jobs,
        "concurrency": concurrency,
        "inter_arrival_ms": round(inter_arrival_s * 1000, 2),
        "simulated_service_ms": round(service_s * 1000, 2),
        "slo_ms": SLO_MS,
        "wall_clock_s": round(wall_s, 4),
        "throughput_jobs_per_sec": round(num_jobs / wall_s, 2),
        "goodput_jobs_per_sec": round(goodput_count / wall_s, 2),
        "goodput_pct": round((goodput_count / num_jobs) * 100, 1),
        "queue_age_p50_ms": pct(queue_ages, 0.50),
        "queue_age_p95_ms": pct(queue_ages, 0.95),
        "e2e_p50_ms": pct(e2e_latencies, 0.50),
        "e2e_p95_ms": pct(e2e_latencies, 0.95),
        "e2e_p99_ms": pct(e2e_latencies, 0.99),
        "peak_worker_utilization": round(max_active / concurrency, 2),
        "retries": 0,
        "dlq_count": 0,
    }


async def run_quota_throttle_scenario() -> dict:
    prefix = f"orchestrator:test_bench_q:{uuid.uuid4().hex[:8]}"
    os.environ["REDIS_STREAM_PREFIX"] = prefix
    os.environ["REDIS_URL"] = REDIS_URL
    await redis_client.close_client()
    client = await redis_client.get_client()

    PROVIDER_REGISTRY["bench_qprov"] = ProviderSpec(
        provider="bench_qprov",
        display_name="Bench Quota Provider",
        credential_env_var="PATH",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        docs_url="",
        default_concurrency=4,
        rpm_limit=12,
        tpm_limit=100000,
        rpd_limit=1000,
    )
    MODEL_REGISTRY["bench-qmodel"] = ModelSpec(
        model_id="bench-qmodel",
        provider="bench_qprov",
        display_name="Bench Quota Model",
        family="bench",
        availability="active",
        free_tier=True,
        requires_billing=False,
        enabled_by_default=True,
        concurrency=4,
        rpm_limit=12,
    )

    qm_w1 = QuotaManager()
    qm_w2 = QuotaManager()
    dispatched = 0
    throttled = 0

    try:
        async def attempt(qm: QuotaManager):
            nonlocal dispatched, throttled
            ok, _reason = await qm.try_acquire_async("bench-qmodel", estimated_tokens=100)
            if ok:
                dispatched += 1
            else:
                throttled += 1

        await asyncio.gather(*[attempt(qm_w1 if i % 2 == 0 else qm_w2) for i in range(20)])
        snap = await qm_w1.status_snapshot_async()
        # Verify Retry-After cooldown blocks both workers
        await qm_w2.record_rate_limit_async("bench-qmodel", retry_after_s=1.5, is_daily=False)
        cd_ok, cd_reason = await qm_w1.try_acquire_async("bench-qmodel", estimated_tokens=100)

        return {
            "rpm_limit": 12,
            "concurrent_attempts": 20,
            "workers": 2,
            "dispatched_within_budget": dispatched,
            "over_budget_dispatches": max(0, dispatched - 12),
            "quota_throttles": throttled,
            "redis_reported_rpm_used": snap["bench_qprov"]["rpm_used"],
            "cooldown_enforced_across_workers": (not cd_ok) and bool(cd_reason and cd_reason.startswith("cooldown_")),
        }
    finally:
        PROVIDER_REGISTRY.pop("bench_qprov", None)
        MODEL_REGISTRY.pop("bench-qmodel", None)
        pfx = _quota_prefix()
        async for k in client.scan_iter(f"{pfx}:bench_qprov:*"):
            await client.delete(k)
        await redis_client.close_client()


async def run_fairness_comparison(policy: str) -> dict:
    """
    Compare FIFO, Priority, and DRR under mixed-size contention (concurrency=2).
    Workload: 12 heavy jobs (45ms, cost=8.0) arrive first, followed immediately
    by 12 medium jobs (20ms, cost=3.0) and 12 light jobs (10ms, cost=1.0).
    """
    workload = []
    t0 = time.perf_counter()
    for i in range(12):
        workload.append({"tenant": "heavy-70b", "cost": 8.0, "service_s": 0.045, "priority": 2, "seq": i})
    for i in range(12):
        workload.append({"tenant": "medium-27b", "cost": 3.0, "service_s": 0.020, "priority": 5, "seq": i})
    for i in range(12):
        workload.append({"tenant": "light-8b", "cost": 1.0, "service_s": 0.010, "priority": 8, "seq": i})

    fifo_q: deque[dict] = deque()
    prio_q = HeapPriorityQueue()
    drr_q = DeficitRoundRobinScheduler(default_quantum=4.0, max_deficit=16.0)

    for item in workload:
        item["submitted_at"] = t0
        if policy == "fifo":
            fifo_q.append(item)
        elif policy == "priority":
            prio_q.push(item, item["priority"])
        else:
            drr_q.enqueue(item["tenant"], item, cost=item["cost"])

    per_tenant_e2e: dict[str, list[float]] = {"heavy-70b": [], "medium-27b": [], "light-8b": []}
    per_tenant_wait: dict[str, list[float]] = {"heavy-70b": [], "medium-27b": [], "light-8b": []}
    all_e2e: list[float] = []
    all_wait: list[float] = []

    def pop_next():
        if policy == "fifo":
            return fifo_q.popleft() if fifo_q else None
        if policy == "priority":
            return prio_q.pop() if prio_q.size() > 0 else None
        res = drr_q.dequeue_next()
        return res[1] if res else None

    sem = asyncio.Semaphore(2)

    async def worker_loop():
        while True:
            item = pop_next()
            if item is None:
                break
            async with sem:
                wait_ms = (time.perf_counter() - item["submitted_at"]) * 1000
                await asyncio.sleep(item["service_s"])
                e2e_ms = (time.perf_counter() - item["submitted_at"]) * 1000
                per_tenant_wait[item["tenant"]].append(wait_ms)
                per_tenant_e2e[item["tenant"]].append(e2e_ms)
                all_wait.append(wait_ms)
                all_e2e.append(e2e_ms)

    await asyncio.gather(worker_loop(), worker_loop())
    wall_s = max(time.perf_counter() - t0, 1e-6)

    # Fairness metric: Jain's Fairness Index over per-tenant inverse mean latency (service responsiveness)
    mean_e2e_by_tenant = [
        1000.0 / max(sum(per_tenant_e2e[t]) / len(per_tenant_e2e[t]), 1.0)
        for t in ("heavy-70b", "medium-27b", "light-8b")
    ]

    return {
        "policy": policy,
        "total_jobs": len(workload),
        "wall_clock_s": round(wall_s, 4),
        "throughput_jobs_per_sec": round(len(workload) / wall_s, 2),
        "queue_age_p95_ms": pct(all_wait, 0.95),
        "overall_p50_ms": pct(all_e2e, 0.50),
        "overall_p95_ms": pct(all_e2e, 0.95),
        "overall_p99_ms": pct(all_e2e, 0.99),
        "light_8b_p50_ms": pct(per_tenant_e2e["light-8b"], 0.50),
        "light_8b_p95_ms": pct(per_tenant_e2e["light-8b"], 0.95),
        "heavy_70b_p95_ms": pct(per_tenant_e2e["heavy-70b"], 0.95),
        "jains_fairness_index": jains_fairness_index(mean_e2e_by_tenant),
        "max_min_responsiveness_ratio": max_min_ratio(mean_e2e_by_tenant),
    }


async def main():
    steady = await run_load_profile("steady", num_jobs=40, concurrency=8, inter_arrival_s=0.005, service_s=0.020)
    burst = await run_load_profile("burst", num_jobs=40, concurrency=8, inter_arrival_s=0.0, service_s=0.020)
    quota = await run_quota_throttle_scenario()
    fairness = [
        await run_fairness_comparison("fifo"),
        await run_fairness_comparison("priority"),
        await run_fairness_comparison("drr"),
    ]

    report = {
        "benchmark_date": datetime.now(timezone.utc).isoformat(),
        "type": "deterministic_mock_systems_benchmark",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "cpu_count": os.cpu_count(),
        },
        "goodput_definition": f"Completed and persisted evaluations with end-to-end latency <= {SLO_MS} ms",
        "load_profiles": [steady, burst],
        "shared_quota_throttling": quota,
        "fairness_comparison": fairness,
    }
    os.makedirs("docs", exist_ok=True)
    with open("docs/BENCHMARK_SYSTEMS_RESULTS.json", "w") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
