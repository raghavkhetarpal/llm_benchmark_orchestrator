# ModelBench — LLM Evaluation, Benchmarking & Observability Platform

> **ModelBench** transforms a distributed Python `asyncio` benchmark orchestrator into a full-stack LLM evaluation platform with a Next.js + TypeScript web interface, centralized free-tier model registry, Redis Streams durable job queue, LLM-as-a-judge rubric scoring, category-aware regression detection, and an isolated Interactive Demo Mode.

![ModelBench Playground & Rubric Visualizations](docs/screenshots/playground_charts.png)

---

## Problem Statement & Target Users

AI engineers and platform teams choosing between LLMs face three recurring questions:
1. **Quality:** Which model produces better responses for a specific task category (coding, math, structured JSON, summarization)?
2. **Latency & Reliability:** How do p50/p95/p99 latencies, token usage, and upstream rate-limit/503 failure rates compare across providers?
3. **Stability:** Does a prompt edit improve scores (A/B testing), and is a model's quality degrading over time (regression monitoring)?

---

## Architecture

```mermaid
graph LR
    UI["Next.js 15 Frontend (frontend/)<br/>10 Views + Recharts + Demo Mode"] -->|"REST / WS"| API["FastAPI Backend (api/main.py)<br/>Rate Limit + CORS + Registry"]
    API -->|"XADD (high/normal/low)"| Redis["Redis 7<br/>Streams + Metrics Cache + Events"]
    API -->|"asyncpg"| PG["PostgreSQL 15 + TimescaleDB<br/>5 Tables + Hypertable"]
    Redis -->|"XREADGROUP / XAUTOCLAIM"| Worker["Dispatcher & Worker Runner<br/>QuotaManager + FairQueue + Backoff"]
    Worker -->|"Semaphore Bounded"| Providers["Groq · Google Gemini · OpenRouter<br/>(OpenAI BYOK disabled by default)"]
    Worker -->|"Isolated Judge Semaphore"| Judge["LLM-as-a-Judge Chain<br/>gpt-oss-120b → qwen3.8-27b → gemini-3.5-flash-lite"]
    Judge --> PG
```

### Job Execution Lifecycle

`Submitted` → `Queued` (Redis Streams priority lane or HeapPriorityQueue) → `Dispatched` (QuotaManager + WeightedFairQueue) → `Executing` (Semaphore-bounded provider SDK) → `Evaluating` (Prompt-injection-isolated LLM Judge + deterministic checks) → `Persisted` (`UNIQUE (job_id, model)` idempotent insert + TimescaleDB `latency_series`) → `Completed` (`done` | `completed_with_errors` | `failed`)

---

## Verified Free-Tier Model & Provider Support (2026-12-07)

All 10 default-enabled models were verified against live provider APIs on `2026-12-07`:

| Provider | Model ID | Free Tier | Context | Role |
|---|---|---|---|---|
| **Groq** | `openai/gpt-oss-120b` | Yes (1,000 RPD / 8,000 TPM) | 128K | Inference + **Primary Judge** |
| **Groq** | `openai/gpt-oss-20b` | Yes (1,000 RPD / 8,000 TPM) | 128K | Fast 20B reasoning |
| **Groq** | `qwen/qwen3.8-27b` | Yes (1,000 RPD / 8,000 TPM) | 128K | Inference + **Fallback Judge #1** |
| **Groq** | `allam-2-7b` | Yes (1,000 RPD / 8,000 TPM) | 4K | Lightweight 7B baseline |
| **Google Gemini** | `gemini-3.5-flash-lite` | Yes (AI Studio Free Tier) | 1M | Inference + **Fallback Judge #2** |
| **Google Gemini** | `gemini-3.8-flash` | Yes (AI Studio Free Tier) | 1M | Frontier Flash (transient 503s retried) |
| **OpenRouter** | `google/gemma-4-26b-a4b-it:free` | Yes (20 RPM / 50 RPD shared) | 256K | Gemma 4 open-weight (`cost=0`) |
| **OpenRouter** | `nvidia/nemotron-3.5-lightning:free` | Yes (20 RPM / 50 RPD shared) | 1M | NVIDIA Nemotron (`cost=0`) |
| **OpenRouter** | `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` | Yes (20 RPM / 50 RPD shared) | 256K | Nemotron 3 Nano (`cost=0`) |
| **OpenRouter** | `openrouter/free` | Yes (20 RPM / 50 RPD shared) | 200K | Zero-cost `:free` auto-router |
| **OpenAI (BYOK)** | `gpt-4o` | **No** (Requires prepaid billing) | 128K | Disabled by default (`ENABLE_PAID_MODELS=false`) |

See [docs/API_COMPATIBILITY_REPORT.md](docs/API_COMPATIBILITY_REPORT.md) for full verification details.

---

## Key Features

- **LLM Playground (`/playground`):** Side-by-side multi-model execution, progressive polling, 5-dimension radar/bar charts, judge rationales, copy & JSON/CSV export.
- **Batch Experiments (`/experiments`):** Run built-in datasets (`core-eval-7`, `coding-algorithms`, `math-and-logic`) or upload CSV/JSON datasets with validation and free-tier batch caps.
- **Prompt A/B Testing (`/ab-testing`):** Compare baseline vs. candidate prompts across identical models with per-dimension score deltas.
- **Leaderboard (`/leaderboard`):** Filterable by time window, category, and provider, with Quality vs. p50 Latency Pareto scatter plot.
- **Live Monitor (`/monitor`):** Real-time WebSocket (`WS /ws/metrics`) queue depth, worker pool utilization, provider RPM/TPM/RPD quota status, DLQ count, and backend lifecycle event feed.
- **Regression Alerts (`/alerts`):** Category-aware sliding-window detector (`REGRESSION_WINDOW`, `REGRESSION_THRESHOLD`).
- **Searchable History (`/history`) & Settings (`/settings`):** Paginated history, dynamic model/provider status, Light/Dark theme, and isolated **Interactive Demo Mode** (no API keys required).

---

## Reproducible Infrastructure Benchmark

Executed via `python scripts/benchmark_infra.py` on `2026-12-07` (`macOS arm64`, `Python 3.11.18`, `10 CPUs`) using `DeterministicMockWorker` (`20ms` simulated provider latency, `N=100` priority-queued jobs per run; see [docs/BENCHMARK_RESULTS.json](docs/BENCHMARK_RESULTS.json)):

| Concurrency | Wall Clock | Throughput | Queue Wait (p50) | End-to-End (p50) | End-to-End (p99) |
|---|---|---|---|---|---|
| 2 | 1.097 s | 91.16 jobs/sec | 0.44 ms | 571.87 ms | 1096.88 ms |
| 5 | 0.4378 s | 228.41 jobs/sec | 1.41 ms | 242.64 ms | 438.00 ms |
| 10 | 0.2229 s | 448.59 jobs/sec | 1.94 ms | 133.88 ms | 223.62 ms |
| 20 | 0.1114 s | 897.98 jobs/sec | 2.44 ms | 66.66 ms | 112.29 ms |

*Limitation: Infrastructure benchmark uses deterministic mock delays (`20ms`) in memory and does not reflect upstream LLM API latency or rate limits.*

---

## Quick Start (Docker Compose)

```bash
cp .env.example .env
# Optional for Live Mode: add GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY
# Demo Mode works in the UI without any API keys.

docker compose up --build
```

- **Frontend:** `http://localhost:3000`
- **FastAPI Docs (OpenAPI):** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`

### Local Development

```bash
# 1. Start Postgres (5433) + Redis (6380)
docker compose up -d postgres redis

# 2. Backend
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn api.main:app --reload --port 8000

# 3. Frontend
cd frontend && npm install && npm run dev
```

---

## Testing

```bash
# Unit tests (45 tests, mocked providers — zero API quota used)
PYTHONPATH="." pytest tests/test_heap_queue.py tests/test_fair_queue.py tests/test_judge.py tests/test_regression.py tests/test_worker_pool.py tests/test_modelbench_core.py -v

# Opt-in live integration tests (requires Postgres, Redis, GROQ_API_KEY)
PYTHONPATH="." pytest tests/test_integration.py -v

# Frontend checks
cd frontend && npm run typecheck && npm run lint && npm run build
```

---

## Security Considerations & Known Limitations

- **API Protection:** Configurable `CORS_ORIGINS`, sliding-window IP rate limiting (`API_RATE_LIMIT_RPM`), sanitized `500` error responses, and optional `API_AUTH_TOKEN` Bearer protection on mutating endpoints.
- **Prompt Injection Defense:** Judge prompts wrap untrusted inputs inside `<untrusted_prompt>` / `<untrusted_response>` tags with explicit delimiter escaping.
- **Known Limitations:** LLM-as-a-judge scores remain heuristic estimates (subject to verbosity/self-preference bias); OpenRouter `:free` accounts share a 50 RPD upstream cap unless topped up; single-host Docker Compose is intended for local/portfolio deployment (public cloud hosting of full backend requires managed Postgres/Redis).

---

## Documentation

- [docs/REPOSITORY_AUDIT.md](docs/REPOSITORY_AUDIT.md) — Original repository forensic audit
- [docs/API_COMPATIBILITY_REPORT.md](docs/API_COMPATIBILITY_REPORT.md) — Live provider/model verification report
- [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) — Technical deep-dive & interview Q&A
- [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) — 90–120s recruiter walkthrough script
