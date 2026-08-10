"""
Burst-load behavior analysis for the N=50 stress test.
Pulls per-job timestamps from Postgres, tests the queueing-backlog hypothesis,
and reports clean numbers for README inclusion.
"""
import asyncio, asyncpg, os, statistics
from dotenv import load_dotenv

load_dotenv()

async def main():
    conn = await asyncpg.connect(os.environ["POSTGRES_DSN"])

    # ── Pull every successful job from the stress-test window ──
    rows = await conn.fetch("""
        SELECT
            j.job_id,
            j.models,
            j.prompt,
            j.created_at                       AS dispatch_ts,
            max(r.created_at)                  AS completion_ts,
            count(r.*)                         AS result_count,
            max(r.retry_count)                 AS max_retry
        FROM jobs j
        JOIN results r ON j.job_id = r.job_id
        WHERE j.status = 'done'
          AND j.created_at < '2026-06-27 18:00:00'
          AND NOT EXISTS (
              SELECT 1 FROM results r2
              WHERE r2.job_id = j.job_id
                AND left(r2.response, 15) = '[Worker Failed]'
          )
        GROUP BY j.job_id, j.models, j.prompt, j.created_at
        ORDER BY j.created_at
    """)

    # ── Partition into Groq-only vs Gemini-containing ──
    groq_jobs = []
    gemini_jobs = []
    for r in rows:
        models = r["models"]
        dur = (r["completion_ts"] - r["dispatch_ts"]).total_seconds()
        entry = {
            "id": str(r["job_id"])[:8],
            "models": models,
            "n_models": len(models),
            "dispatch": r["dispatch_ts"],
            "completion": r["completion_ts"],
            "duration": dur,
            "result_count": r["result_count"],
            "max_retry": r["max_retry"],
        }
        has_gemini = any("gemini" in m for m in models)
        if has_gemini:
            gemini_jobs.append(entry)
        else:
            groq_jobs.append(entry)

    # ── Helper: print a provider block with correlation analysis ──
    def analyse(jobs, label):
        if not jobs:
            print(f"\n{'='*60}\n{label}: 0 jobs\n")
            return

        print(f"\n{'='*60}")
        print(f"{label}: {len(jobs)} jobs")
        print(f"{'='*60}")

        # Assign dispatch-order position (1-indexed)
        for i, j in enumerate(jobs):
            j["position"] = i + 1

        # Print table
        print(f"{'Pos':>3}  {'ID':8}  {'Models':>1}  {'Retry':>5}  {'Results':>7}  "
              f"{'Dispatch':>15}  {'Completed':>15}  {'Duration':>8}")
        print("-" * 90)
        for j in jobs:
            print(f"{j['position']:3d}  {j['id']:8}  {j['n_models']:>1}  "
                  f"{j['max_retry']:5d}  {j['result_count']:7d}  "
                  f"{j['dispatch'].time()!s:>15}  {j['completion'].time()!s:>15}  "
                  f"{j['duration']:7.2f}s")

        durations = [j["duration"] for j in jobs]
        positions = [j["position"] for j in jobs]

        # ── Pearson correlation (position vs duration) ──
        n = len(durations)
        mean_p = sum(positions) / n
        mean_d = sum(durations) / n
        cov = sum((p - mean_p) * (d - mean_d) for p, d in zip(positions, durations)) / n
        std_p = (sum((p - mean_p) ** 2 for p in positions) / n) ** 0.5
        std_d = (sum((d - mean_d) ** 2 for d in durations) / n) ** 0.5
        r_val = cov / (std_p * std_d) if std_p * std_d > 0 else 0.0

        print(f"\nPearson r(position, duration) = {r_val:.4f}")

        # ── Front-of-queue vs back-of-queue medians ──
        third = max(1, n // 3)
        front = sorted(durations[:third])
        back = sorted(durations[-third:])
        mid = sorted(durations[third:-third]) if n > 2 * third else []

        print(f"\nFront-of-queue (positions 1–{third}, n={len(front)}):")
        print(f"  median = {statistics.median(front):.2f}s, "
              f"min = {min(front):.2f}s, max = {max(front):.2f}s")
        if mid:
            print(f"Mid-queue (positions {third+1}–{n - third}, n={len(mid)}):")
            print(f"  median = {statistics.median(mid):.2f}s, "
                  f"min = {min(mid):.2f}s, max = {max(mid):.2f}s")
        print(f"Back-of-queue (positions {n - third + 1}–{n}, n={len(back)}):")
        print(f"  median = {statistics.median(back):.2f}s, "
              f"min = {min(back):.2f}s, max = {max(back):.2f}s")

        # ── Check confounders ──
        # 1. Multi-model jobs vs single-model jobs
        single = [j["duration"] for j in jobs if j["n_models"] == 1]
        multi = [j["duration"] for j in jobs if j["n_models"] > 1]
        if single and multi:
            print(f"\nSingle-model jobs (n={len(single)}): "
                  f"median={statistics.median(single):.2f}s")
            print(f"Multi-model jobs  (n={len(multi)}): "
                  f"median={statistics.median(multi):.2f}s")

        # 2. Any retries?
        retried = [j for j in jobs if j["max_retry"] > 0]
        print(f"\nJobs with retry_count > 0: {len(retried)}")
        for j in retried:
            print(f"  {j['id']} position={j['position']} "
                  f"max_retry={j['max_retry']} duration={j['duration']:.2f}s")

    analyse(groq_jobs, "GROQ-ONLY JOBS")
    analyse(gemini_jobs, "GEMINI-CONTAINING JOBS")

    await conn.close()

asyncio.run(main())
