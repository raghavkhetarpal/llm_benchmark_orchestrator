# ModelBench — LLM Benchmark Orchestrator

**Live Public Demo (Vercel):** [https://modelbench-eight.vercel.app](https://modelbench-eight.vercel.app)

**ModelBench** is a pre-release regression-check platform for teams shipping AI customer-support responses. It runs identical versioned test prompts across candidate LLM providers under shared quota controls, scores responses with a fixed LLM-as-a-judge + deterministic checks, and surfaces quality, latency, token usage, and upstream failures before a model change is released.

### Public Demo Mode vs. Local Live-Inference Mode

- **Public Demo Mode (`NEXT_PUBLIC_DEMO_ONLY=true`, hosted on Vercel):** Runs completely standalone with no FastAPI backend, PostgreSQL, Redis, or external LLM API keys. Serves sanitized recorded benchmark runs (`support-regression-5 v1.0.0`), measured infrastructure benchmark tables, interactive Recharts visualizations, and a 7-step simulated execution replay. Arbitrary live inference is disabled.
- **Local Live-Inference Mode (Docker Compose):** Runs the full FastAPI API, independent worker processes, PostgreSQL/TimescaleDB, Redis Streams, and live free-tier LLM calls (Groq, Google Gemini, OpenRouter).

| Overview (Public Demo) | Playground Execution Replay |
|---|---|
| ![ModelBench Overview](assets/screenshots/overview_demo.png) | ![ModelBench Playground Replay](assets/screenshots/playground_replay.png) |

---

## Customer-Support Regression Workflow

1. **Select a versioned suite:** Use `support-regression-5` (`v1.0.0`, 5 synthetic customer-support prompts covering refund policy, account recovery, outage comms, billing triage, and JSON ticket routing) or `core-eval-7` / custom CSV/JSON via `/experiments` or `/playground`.
2. **Dispatch matched runs:** Submit the same prompts and generation settings (`temperature`, `max_tokens`) across selectable free-tier models (`qwen/qwen3.8-27b` on Groq, `gemini-3.5-flash-lite` on Gemini, `google/gemma-4-26b-a4b-it:free` on OpenRouter).
3. **Inspect results & failures:** Review per-prompt rubric scores (`accuracy`, `relevance`, `coherence`, `safety`, `conciseness`), deterministic check outcomes (`contains`, `json_valid`, etc.), end-to-end latency, total token usage, and explicit `rate_limit` / `empty_response` failures in the minimal Pico.css UI (`/playground`, `/experiments`, `/history`, `/leaderboard`, `/monitor`, `/alerts`).

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js 15 + Pico.css UI (:3000)\n10 Views + Recharts + Demo Mode"] -->|HTTP / WS| API["FastAPI API (:8000)\nOutbox + Idempotency"]
    API -->|TX: jobs + job_outbox + idempotency| PG[("PostgreSQL 15 + TimescaleDB\nUNIQUE(job_id, model)")]
    API -->|Lua enqueue_units_atomic| RS[("Redis Streams\nhigh / normal / low")]
    RS -->|WRR 5:3:2 + XAUTOCLAIM| W["Worker Processes (Dispatcher)\nQuotaManager + Heartbeat"]
    W -->|Groq / Gemini / OpenRouter :free| LLM["External Free-Tier Providers"]
    W -->|Fixed Groq Judge json_object| J["openai/gpt-oss-120b\n(JUDGE_STRICT=true)"]
    J -->|ON CONFLICT DO NOTHING| PG
    W -->|Lua ack_if_owner| RS
```

- **API (`api/`):** FastAPI service handling `/benchmark/run`, `/benchmark/compare`, `/experiments`, `/models`, `/providers`, `/datasets`, `/metrics/*`, `/alerts`, and `/health`. Single- and multi-job submissions persist jobs, `job_outbox` rows, and `(idempotency_key, endpoint)` `request_hash` fingerprints inside one PostgreSQL transaction before enqueueing to Redis Streams.
- **Queue & Workers (`scheduler/`):** Redis Streams (`high` / `normal` / `low` priority lanes) with shared Redis WRR lane cursor (`5:3:2`), `XAUTOCLAIM` stale-job recovery, best-effort PEL claim heartbeats (`renew_claim_if_owner`), atomic Lua `ack_if_owner`, and bounded `RATE_LIMIT_MAX_RETRIES` (`1` by default) respecting `Retry-After`.
- **Quota Control (`scheduler/quota_manager.py`):** Redis Lua sliding-window RPM, 90% TPM reservation, daily RPD, and cooldown tracking across worker processes (failing closed in `redis_streams` mode if Redis is unreachable).
- **Evaluation (`evaluator/`):** Prompt-injection-isolated `LLMJudge` (`<untrusted_prompt>` / `<untrusted_response>` delimiter escaping), optional deterministic checks, `response_format={"type": "json_object"}` with at most one bounded correction retry, and empty-response rejection (`error_kind="empty_response"`, unscored). In `JUDGE_STRICT=true` mode, scoring uses a single fixed Groq judge (`openai/gpt-oss-120b`) independent of candidate models.
- **Storage (`db/`):** PostgreSQL 15 + TimescaleDB with `UNIQUE(job_id, model)` idempotent result + score transactions.
- **Frontend (`frontend/`):** Next.js 15 + TypeScript + Pico.css v2 (`data-theme="light"`, centered `1024px` layout, no silent demo fallbacks, free-tier-only model selection).

---

## Local Run Instructions

### Docker Compose (Recommended)

```bash
cp .env.example .env
# Add free-tier keys: GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY
# Keep ENABLE_PAID_MODELS=false (OpenAI gpt-4o is disabled by default)

JUDGE_STRICT=true JUDGE_CONCURRENCY=1 RATE_LIMIT_MAX_RETRIES=1 docker compose up -d --build
```

- **Frontend:** `http://localhost:3000`
- **FastAPI OpenAPI Docs:** `http://localhost:8000/docs`
- **Health Check:** `http://localhost:8000/health`

### Local Backend & Frontend

```bash
docker compose up -d postgres redis

python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn api.main:app --reload --port 8000
# In a separate terminal:
python -m scheduler.worker_runner

cd frontend && npm install && npm run dev
```

---

## Verified Evidence

- **Backend unit & reliability suite:** `PYTHONPATH="." .venv/bin/pytest tests/test_judge.py tests/test_heap_queue.py tests/test_fair_queue.py tests/test_regression.py tests/test_worker_pool.py tests/test_modelbench_core.py tests/test_p0_p1_queue.py tests/test_benchmark_systems_metrics.py -v` (**70 passed** with mocked providers and isolated local PostgreSQL/Redis test namespaces).
- **Frontend static checks:** `cd frontend && npm run typecheck && npm run lint && npm run build` (0 errors, 13 static routes).
- **Pre-release support regression benchmark (`support-regression-5` `v1.0.0`, 5 synthetic prompts, `temperature=0`, `max_tokens=256`, `15s` pacing, fixed Groq judge `openai/gpt-oss-120b`):**
  - `qwen/qwen3.8-27b` (Groq): `5/5` submitted, `5/5` non-empty, `5/5` scored (`8.8–10.0`, `240–888 ms`, `95–313` total tokens), `0` errors.
  - `gemini-3.5-flash-lite` (Gemini): `5/5` submitted, `5/5` non-empty, `5/5` scored (`9.4–10.0`, `1,060–1,990 ms`, `81–303` total tokens), `0` errors.
  - `google/gemma-4-26b-a4b-it:free` (OpenRouter): `5/5` submitted, `3/5` non-empty, `3/5` scored (`9.8` on Prompts 2–4, `3,055–6,241 ms`, `83–274` total tokens), `2/5` failed (`HTTP 429 rate_limit`, `retry_count=1` on Prompts 1 and 5).
- **Paid-model record:** `gpt-4o` (OpenAI) is disabled (`ENABLE_PAID_MODELS=false`). In an earlier authorized integration run, `gpt-4o` returned `HTTP 429` due to no account credits and produced no successful result; it was not retried.

---

## Known Limitations

- **At-least-once external provider calls:** Worker crashes after provider invocation or visibility-timeout expiry can repeat upstream LLM requests; PostgreSQL `UNIQUE(job_id, model)` deduplicates persisted rows only.
- **Process-local DRR & best-effort heartbeat:** `DeficitRoundRobinScheduler` buffering is process-local per worker, and PEL claim renewal (`renew_claim_if_owner`) is best-effort.
- **Conservative TPM heuristic:** Pre-dispatch token reservations use `len(prompt) // 4 + max_tokens` rather than an exact tokenizer.
- **Free-tier quota & sample size:** OpenRouter `:free` endpoints can still return `HTTP 429` under shared upstream load even with `15s` pacing; the 5-prompt synthetic run is a portfolio demonstration, not a statistically significant or production-readiness claim.
- **UI table headers:** Pico.css v2 is used without custom CSS, so sticky table headers are omitted.
