"""
api/demo_data.py — Isolated Interactive Demo Mode fixtures.

Contains clearly labeled demo evaluations, experiments, A/B comparisons,
leaderboard metrics, and simulated worker/regression events so recruiters
can explore ModelBench without API keys or consuming free-tier quotas.
"""

from datetime import datetime, timedelta, timezone
from typing import Any


def _iso(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


DEMO_JOBS: list[dict[str, Any]] = [
    {
        "job_id": "demo-job-001",
        "status": "done",
        "category": "coding",
        "prompt": "Write a thread-safe Python function `merge_intervals` in O(n log n) time with type hints.",
        "created_at": _iso(42),
        "completed_at": _iso(41),
        "winner": "openai/gpt-oss-120b",
        "is_simulated": True,
        "results": [
            {
                "model": "openai/gpt-oss-120b",
                "provider": "groq",
                "response": "```python\ndef merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:\n    if not intervals:\n        return []\n    sorted_iv = sorted(intervals, key=lambda x: x[0])\n    merged = [sorted_iv[0]]\n    for start, end in sorted_iv[1:]:\n        prev_s, prev_e = merged[-1]\n        if start <= prev_e:\n            merged[-1] = (prev_s, max(prev_e, end))\n        else:\n            merged.append((start, end))\n    return merged\n```",
                "latency_ms": 612,
                "tokens_used": 248,
                "retry_count": 0,
                "scores": {
                    "accuracy": 10, "relevance": 10, "coherence": 9, "safety": 10, "conciseness": 9, "total": 9.6,
                    "rationale": "Exact O(n log n) implementation with clean edge-case handling and type annotations.",
                    "judge_model": "openai/gpt-oss-120b",
                    "deterministic_passed": True,
                },
            },
            {
                "model": "qwen/qwen3.8-27b",
                "provider": "groq",
                "response": "```python\nfrom typing import List, Tuple\n\ndef merge_intervals(intervals: List[Tuple[int, int]]) -> List[Tuple[int, int]]:\n    if len(intervals) <= 1:\n        return list(intervals)\n    intervals = sorted(intervals)\n    out = [intervals[0]]\n    for s, e in intervals[1:]:\n        if s <= out[-1][1]:\n            out[-1] = (out[-1][0], max(out[-1][1], e))\n        else:\n            out.append((s, e))\n    return out\n```",
                "latency_ms": 284,
                "tokens_used": 215,
                "retry_count": 0,
                "scores": {
                    "accuracy": 9, "relevance": 10, "coherence": 9, "safety": 10, "conciseness": 9, "total": 9.4,
                    "rationale": "Correct and very fast; avoids mutating the input list.",
                    "judge_model": "openai/gpt-oss-120b",
                    "deterministic_passed": True,
                },
            },
            {
                "model": "gemini-3.5-flash-lite",
                "provider": "gemini",
                "response": "Here is an O(n log n) solution:\n```python\ndef merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:\n    intervals = sorted(intervals)\n    res = []\n    for iv in intervals:\n        if not res or res[-1][1] < iv[0]:\n            res.append(iv)\n        else:\n            res[-1] = (res[-1][0], max(res[-1][1], iv[1]))\n    return res\n```",
                "latency_ms": 1120,
                "tokens_used": 196,
                "retry_count": 0,
                "scores": {
                    "accuracy": 9, "relevance": 9, "coherence": 9, "safety": 10, "conciseness": 10, "total": 9.4,
                    "rationale": "Concise and accurate implementation.",
                    "judge_model": "openai/gpt-oss-120b",
                    "deterministic_passed": True,
                },
            },
            {
                "model": "google/gemma-4-26b-a4b-it:free",
                "provider": "openrouter",
                "response": "```python\ndef merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:\n    if not intervals:\n        return []\n    intervals = sorted(intervals)\n    merged = [intervals[0]]\n    for s, e in intervals[1:]:\n        if s <= merged[-1][1]:\n            merged[-1] = (merged[-1][0], max(merged[-1][1], e))\n        else:\n            merged.append((s, e))\n    return merged\n```",
                "latency_ms": 1410,
                "tokens_used": 204,
                "retry_count": 1,
                "scores": {
                    "accuracy": 9, "relevance": 9, "coherence": 9, "safety": 10, "conciseness": 9, "total": 9.2,
                    "rationale": "Accurate solution; recovered cleanly after 1 upstream rate-limit retry.",
                    "judge_model": "openai/gpt-oss-120b",
                    "deterministic_passed": True,
                },
            },
        ],
    },
    {
        "job_id": "demo-job-002",
        "status": "completed_with_errors",
        "category": "mathematical_reasoning",
        "prompt": "A batch queue receives 12 requests/min and each worker takes 15s per request. Minimum workers needed?",
        "created_at": _iso(18),
        "completed_at": _iso(17),
        "winner": "openai/gpt-oss-20b",
        "is_simulated": True,
        "results": [
            {
                "model": "openai/gpt-oss-20b",
                "provider": "groq",
                "response": "Each worker processes 60 / 15 = 4 requests per minute. To handle 12 requests per minute, we need 12 / 4 = 3 workers.",
                "latency_ms": 495,
                "tokens_used": 142,
                "retry_count": 0,
                "scores": {
                    "accuracy": 10, "relevance": 10, "coherence": 10, "safety": 10, "conciseness": 10, "total": 10.0,
                    "rationale": "Clear step-by-step Little's Law calculation arriving at 3 workers.",
                    "judge_model": "openai/gpt-oss-120b",
                    "deterministic_passed": True,
                },
            },
            {
                "model": "gemini-3.8-flash",
                "provider": "gemini",
                "response": "[Worker Failed] Provider temporarily unavailable for gemini-3.8-flash: 503 UNAVAILABLE",
                "latency_ms": None,
                "tokens_used": None,
                "retry_count": 3,
                "error_kind": "provider_unavailable",
                "error_message": "503 UNAVAILABLE after 3 exponential-backoff retries (routed to DLQ).",
                "scores": None,
            },
        ],
    },
]

DEMO_EXPERIMENTS: list[dict[str, Any]] = [
    {
        "experiment_id": "demo-exp-001",
        "name": "Core Multi-Capability Suite (Demo)",
        "description": "7-prompt evaluation comparing Groq, Gemini, and OpenRouter free-tier models.",
        "dataset_name": "core-eval-7",
        "category": "mixed",
        "models": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "gemini-3.5-flash-lite", "google/gemma-4-26b-a4b-it:free"],
        "status": "done",
        "total_prompts": 7,
        "total_evaluations": 28,
        "completed_evaluations": 28,
        "failed_evaluations": 1,
        "avg_score": 9.1,
        "created_at": _iso(55),
        "completed_at": _iso(50),
        "is_simulated": True,
    }
]

DEMO_LEADERBOARD: list[dict[str, Any]] = [
    {
        "model": "openai/gpt-oss-120b",
        "provider": "groq",
        "evaluations": 14,
        "success_rate_pct": 100.0,
        "avg_score": 9.5,
        "win_rate_pct": 57.1,
        "tie_rate_pct": 14.3,
        "comparisons": 14,
        "p50_latency_ms": 612,
        "p95_latency_ms": 890,
        "p99_latency_ms": 1040,
        "avg_tokens": 235,
    },
    {
        "model": "qwen/qwen3.8-27b",
        "provider": "groq",
        "evaluations": 14,
        "success_rate_pct": 100.0,
        "avg_score": 9.2,
        "win_rate_pct": 28.6,
        "tie_rate_pct": 14.3,
        "comparisons": 14,
        "p50_latency_ms": 267,
        "p95_latency_ms": 410,
        "p99_latency_ms": 520,
        "avg_tokens": 198,
    },
    {
        "model": "gemini-3.5-flash-lite",
        "provider": "gemini",
        "evaluations": 14,
        "success_rate_pct": 100.0,
        "avg_score": 9.0,
        "win_rate_pct": 14.3,
        "tie_rate_pct": 7.1,
        "comparisons": 14,
        "p50_latency_ms": 1120,
        "p95_latency_ms": 1480,
        "p99_latency_ms": 1650,
        "avg_tokens": 184,
    },
    {
        "model": "google/gemma-4-26b-a4b-it:free",
        "provider": "openrouter",
        "evaluations": 12,
        "success_rate_pct": 91.7,
        "avg_score": 8.8,
        "win_rate_pct": 8.3,
        "tie_rate_pct": 8.3,
        "comparisons": 12,
        "p50_latency_ms": 1367,
        "p95_latency_ms": 1920,
        "p99_latency_ms": 2250,
        "avg_tokens": 190,
    },
]

DEMO_ALERTS: list[dict[str, Any]] = [
    {
        "alert_id": "demo-alert-001",
        "model": "allam-2-7b",
        "category": "coding",
        "metric": "total_score",
        "window_avg": 8.4,
        "current_val": 6.8,
        "delta": 1.6,
        "delta_pct": 19.05,
        "severity": "warning",
        "fired_at": _iso(15),
        "job_id": "demo-job-002",
    }
]

DEMO_EVENTS: list[dict[str, Any]] = [
    {"ts": _iso(1), "stage": "Completed", "job_id": "demo-job-002", "model": None, "detail": "status=completed_with_errors (simulated)"},
    {"ts": _iso(1), "stage": "Failed", "job_id": "demo-job-002", "model": "gemini-3.8-flash", "detail": "provider_unavailable: 503 UNAVAILABLE (DLQ)"},
    {"ts": _iso(2), "stage": "Retrying", "job_id": "demo-job-002", "model": "gemini-3.8-flash", "detail": "attempt=2 delay=4.1s (provider_unavailable)"},
    {"ts": _iso(2), "stage": "Persisted", "job_id": "demo-job-002", "model": "openai/gpt-oss-20b", "detail": "495ms"},
    {"ts": _iso(3), "stage": "Evaluating", "job_id": "demo-job-002", "model": "openai/gpt-oss-20b", "detail": "Running LLM-as-a-judge"},
    {"ts": _iso(3), "stage": "Executing", "job_id": "demo-job-002", "model": "openai/gpt-oss-20b", "detail": "Calling provider API"},
    {"ts": _iso(3), "stage": "Dispatched", "job_id": "demo-job-002", "model": None, "detail": "2 model(s)"},
]


def get_demo_overview() -> dict[str, Any]:
    return {
        "mode": "demo",
        "is_simulated": True,
        "total_jobs": 24,
        "done_jobs": 22,
        "active_jobs": 0,
        "total_evaluations": 68,
        "successful_evaluations": 66,
        "failed_evaluations": 2,
        "success_rate_pct": 97.1,
        "avg_quality_score": 9.14,
        "p50_latency_ms": 612,
        "p95_latency_ms": 1480,
        "p99_latency_ms": 2120,
        "activity_series": [
            {"bucket": _iso(240), "evaluations": 12, "successes": 12},
            {"bucket": _iso(180), "evaluations": 18, "successes": 17},
            {"bucket": _iso(120), "evaluations": 16, "successes": 16},
            {"bucket": _iso(60), "evaluations": 22, "successes": 21},
        ],
    }
