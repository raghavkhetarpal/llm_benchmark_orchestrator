"""
scripts/benchmark_infra.py — Reproducible infrastructure benchmark for ModelBench.

Measures HeapPriorityQueue + WeightedFairQueue + WorkerPool concurrency scaling
using a deterministic mock worker (zero external API calls or quota usage).
Saves raw JSON results to docs/BENCHMARK_RESULTS.json.
"""

import asyncio
from datetime import datetime, timezone
import json
import os
import platform
import time
import uuid

from scheduler.fair_queue import WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from workers.base_worker import BaseWorker, WorkerError
from workers.metrics import JobMetrics
from workers.pool import WorkerPool


class DeterministicMockWorker(BaseWorker):
    def __init__(self, model_id: str, semaphore_limit: int, sim_delay_s: float = 0.02, fail_every: int = 0):
        super().__init__(model_id, semaphore_limit)
        self.sim_delay_s = sim_delay_s
        self.fail_every = fail_every
        self._calls = 0

    async def run(self, job: dict) -> tuple[str, JobMetrics]:
        self._calls += 1
        start = time.perf_counter()
        await asyncio.sleep(self.sim_delay_s)
        if self.fail_every > 0 and self._calls % self.fail_every == 0:
            raise WorkerError("Injected transient failure", model=self.model_id, job_id=job["job_id"], is_retryable=True)
        ms = int((time.perf_counter() - start) * 1000)
        return "mock-ok", JobMetrics(job_id=job["job_id"], model=self.model_id, latency_ms=ms, tokens_used=42)


def percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * p))
    return round(sorted_vals[idx], 2)


async def run_scaling_case(num_jobs: int, concurrency: int, sim_delay_s: float = 0.02) -> dict:
    hq = HeapPriorityQueue()
    fq = WeightedFairQueue(model_weights={"mock-model": concurrency * 100}, default_tokens=0)

    for i in range(num_jobs):
        hq.push({"job_id": str(uuid.uuid4()), "prompt": f"bench-{i}", "priority": (i % 10) + 1, "created_at": time.perf_counter()}, (i % 10) + 1)

    pool = WorkerPool(DeterministicMockWorker, "mock-model", concurrency=concurrency)
    pool.worker.sim_delay_s = sim_delay_s  # type: ignore[attr-defined]

    wait_ms: list[float] = []
    e2e_ms: list[float] = []
    t0 = time.perf_counter()

    async def process_one(job: dict):
        dq_t = time.perf_counter()
        wait_ms.append((dq_t - job["created_at"]) * 1000)
        if fq.can_dispatch("mock-model"):
            fq.consume("mock-model")
        await pool.submit(job)
        e2e_ms.append((time.perf_counter() - job["created_at"]) * 1000)

    tasks = []
    while hq.size() > 0:
        job = hq.pop(timeout=0.1)
        tasks.append(asyncio.create_task(process_one(job)))
    await asyncio.gather(*tasks)

    wall_s = time.perf_counter() - t0
    wait_ms.sort()
    e2e_ms.sort()
    return {
        "num_jobs": num_jobs,
        "concurrency": concurrency,
        "simulated_provider_delay_ms": int(sim_delay_s * 1000),
        "wall_clock_s": round(wall_s, 4),
        "throughput_jobs_per_sec": round(num_jobs / wall_s, 2),
        "queue_wait_p50_ms": percentile(wait_ms, 0.50),
        "queue_wait_p95_ms": percentile(wait_ms, 0.95),
        "e2e_p50_ms": percentile(e2e_ms, 0.50),
        "e2e_p95_ms": percentile(e2e_ms, 0.95),
        "e2e_p99_ms": percentile(e2e_ms, 0.99),
    }


async def main():
    cases = []
    for conc in (2, 5, 10, 20):
        cases.append(await run_scaling_case(num_jobs=100, concurrency=conc, sim_delay_s=0.02))

    report = {
        "benchmark_date": datetime.now(timezone.utc).isoformat(),
        "type": "deterministic_mock_infrastructure",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
        },
        "workload": "100 priority-queued jobs per concurrency level with 20ms simulated provider latency",
        "limitations": [
            "Uses DeterministicMockWorker (asyncio.sleep(0.02)) — does not reflect upstream LLM API network latency or rate-limit throttling.",
            "In-memory execution without PostgreSQL or Redis network round-trips.",
        ],
        "results": cases,
    }
    os.makedirs("docs", exist_ok=True)
    with open("docs/BENCHMARK_RESULTS.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
