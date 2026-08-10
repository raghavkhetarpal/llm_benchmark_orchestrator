# Distributed LLM Benchmark Orchestrator

A distributed task orchestrator for evaluating Large Language Models (LLMs) across multiple providers (Groq, OpenAI, Gemini). Built to demonstrate distributed systems principles, concurrency control, and synchronization for a Google SWE internship application.

## Architecture

The system accepts benchmarking jobs via a REST API, queues them based on priority, and dispatches them asynchronously to specific LLM provider pools. Provider calls are strictly throttled using a token-bucket fair queue and bounded semaphores to prevent API rate limit violations. Completed responses are routed to a deterministic LLM-as-a-judge evaluator for scoring, persisted to PostgreSQL, and streamed via WebSockets to a live dashboard.

```mermaid
graph TD
    Client[Client] -->|POST /benchmark/run| API[FastAPI Layer]
    API -->|Push| Heap[In-Memory Priority Queue]
    Heap -->|Pop| Dispatcher[Async Dispatcher]
    Dispatcher -->|Check Limits| FairQueue[Token Bucket / Weighted Fair Queue]
    FairQueue -->|Acquire| Workers[Worker Pools]
    
    subgraph Pools
        Workers --> Groq[Groq API]
        Workers --> OpenAI[OpenAI API]
        Workers --> Gemini[Gemini API]
    end
    
    Workers -->|Result| Judge[LLM Judge / Evaluator]
    Judge -->|Score| DB[(PostgreSQL / TimescaleDB)]
    DB -->|Snapshot Task| Redis[(Redis Metrics Snapshot Cache)]
    WS[WebSocket Handler] -->|Poll 2s Interval| Redis
    WS -->|Real-time Updates| Dashboard[Streamlit Dashboard]
```

## Tech Stack

*   **Backend:** Python 3.12, FastAPI, `asyncio`, `structlog` (for structured JSON telemetry).
*   **Concurrency & Synchronization:**
    *   **In-Process Priority Queue:** Job scheduling uses a thread-safe binary heap (`heapq` + `threading.Condition`).
    *   **Weighted Fair Queue:** Provider limits are managed via per-model token buckets.
    *   **Resiliency:** Dead Letter Queue (DLQ) + exponential backoff retry cycles.
    *   **Worker Pools:** Pure `asyncio` (non-blocking I/O) with bounded semaphores; no threads or multiprocessing.
*   **Databases:** 
    *   **PostgreSQL + TimescaleDB:** Primary storage, leveraging TimescaleDB hypertables and continuous aggregates (`percentile_cont()` vs `percentile_agg()`) for rapid time-series latency analysis.
    *   **Redis:** Metrics Snapshot Cache polled periodically by the WebSocket handler.
*   **Frontend:** Streamlit (real-time metrics dashboard) connecting via WebSockets.

## Setup Instructions

1.  **Start Infrastructure:**
    Use Docker Compose to spin up the PostgreSQL and Redis containers. The API and dashboard will be run locally.
    ```bash
    docker compose up -d postgres redis
    ```

2.  **Configuration:**
    Copy `.env.example` to `.env` and fill in your API keys and connection strings.
    *(Note: The Postgres port is configured to 5433 to avoid conflicts with native PostgreSQL services on dev machines).*
    ```bash
    POSTGRES_DSN="postgresql://user:pass@localhost:5433/orchestrator"
    REDIS_URL="redis://localhost:6379/0"
    GROQ_API_KEY="..."
    GEMINI_API_KEY="..."
    OPENAI_API_KEY="..."
    ```

3.  **Run Migrations:**
    Migrations apply automatically via `docker-entrypoint-initdb.d` (`001_initial.sql` + user-creation script) when the Postgres container starts. No manual script execution is required.

4.  **Start Services:**
    Run the API server and the background dispatcher:
    ```bash
    uvicorn api.main:app --reload --port 8000
    ```
    In a separate terminal, start the Streamlit dashboard:
    ```bash
    PYTHONPATH="." streamlit run dashboard/app.py
    ```
5.  **Submit a Benchmark Job:**
    Submit a multi-model job to evaluate prompts across available providers:
    ```bash
    curl -X POST "http://localhost:8000/benchmark/run" \
         -H "Content-Type: application/json" \
         -d '{
               "prompt": "Explain the difference between processes and threads.",
               "models": ["llama-3.1-8b-instant", "llama-3.3-70b-versatile"],
               "priority": 1
             }'
    ```

## Benchmark Results

The following metrics were collected during an N=50 burst-load stress test against live API endpoints, using a mix of single-model and multi-model jobs. 

### Latency

*   `gemini-3.5-flash`: p50 = 1962ms, p99 = 2573ms
*   `llama-3.3-70b-versatile`: p50 = 213ms, p99 = 1726ms
*   `llama-3.1-8b-instant`: p50 = 2156ms, p99 = 2255ms

### Steady-State Throughput (Burst-Load Execution)

These numbers represent throughput under burst load (50 concurrent submissions), bounded by worker concurrency and provider API rate limits. They do not represent sustained maximum theoretical throughput.

*   **Aggregate Full-Mix:** 0.24 jobs/sec (43 jobs processed over 179.7s)
*   **Groq-Only Subset:** 0.16 jobs/sec (28 jobs processed over 178.8s)

### Behavior Under Burst Load

Under a burst of 50 concurrent job submissions, completion latency scaled linearly with queue position behind bounded worker concurrency (Pearson r = 0.96 for both Groq and Gemini pools). Front-of-queue jobs (first 9 Groq jobs dispatched) completed in a median of 21.5s; back-of-queue jobs (last 9 dispatched) took a median of 135.5s — a 6.3× increase attributable entirely to FIFO wait time, with zero retries across all 43 successful jobs. Single-model and multi-model jobs showed no significant duration difference when controlling for queue position, confirming that the variance is caused by bounded worker concurrency draining a burst-submitted backlog, not by provider-side latency variance or retry/backoff overhead.

### Provider Reliability & Quota Exhaustion

During testing, the system encountered hard provider limits (specifically, the Gemini Free Tier limit of 20 requests per day, per model). The orchestrator handled the provider-side failure exactly as designed: the `429 Resource Exhausted` exceptions were intercepted by the worker loop, triggered the exponential backoff retry mechanism, and eventually routed the failing jobs to the Dead Letter Queue (DLQ) after max retries were exceeded. This resulted in zero data loss, zero application crashes, and allowed concurrent healthy jobs on other providers (Groq) to continue executing without interference.

## Known Limitations

*   **LLM Judge Variance:** The LLM-as-a-judge scoring pipeline has inherent variance. Even with `temperature=0` and rigidly anchored grading rubrics, the scores are directional indicators, not a ground-truth oracle.
*   **Concurrency vs. Cumulative Quotas:** Worker-pool semaphores throttle concurrent execution (e.g., max 5 in-flight requests), but they do not account for cumulative provider quota limits (like Gemini's 20 requests/day). A global rate limiter (e.g., token bucket over 24 hours) would be required to prevent exhaustion.
*   **Single-Node Deployment:** The dispatcher is designed to run as a singleton background task within the FastAPI lifespan. It does not currently scale horizontally across multiple instances without risking duplicate job acquisition from the heap.
*   **Error Sentinels in DB:** Jobs that exhaust their retries and land in the DLQ write `[Worker Failed] ...` strings directly into the `results.response` column. Anyone querying the database directly must filter these out (e.g., `WHERE left(response, 15) != '[Worker Failed]'`).

## Testing

The project maintains full coverage of the critical path, spanning unit tests for the fair queue and async components, to end-to-end integration tests hitting live databases. 

*   **36 tests passing.**
*   Integration tests validating success, partial failure (DLQ), and retry flows can be found in [`tests/test_integration.py`](tests/test_integration.py).
