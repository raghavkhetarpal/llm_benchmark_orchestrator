"""
api/main.py — FastAPI application entrypoint for ModelBench.

Includes:
- dotenv loading at startup
- Secure CORS configuration
- Lightweight sliding-window API rate limiter & optional bearer auth guard
- Sanitized error envelopes (no raw stack/secret leakage)
- Lifespan startup/shutdown for Postgres, Redis, Dispatcher, and Metrics Snapshot Loop
- Real-time WS /ws/metrics feed
"""

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
import os
import time
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import structlog

load_dotenv()

structlog.configure(
    processors=[
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.dict_tracebacks,
        structlog.processors.JSONRenderer(),
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)
logging.basicConfig(level=logging.INFO, format="%(message)s")

from api.routes import benchmark, demo, experiments, health, metrics, models
from api.schemas import Alert, MetricsSnapshot, WinRateEntry
from db import postgres, redis_client
from evaluator.judge import LLMJudge
from evaluator.regression import RegressionDetector
from scheduler import redis_streams
from scheduler.dispatcher import Dispatcher, get_recent_events
from scheduler.fair_queue import WeightedFairQueue
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.quota_manager import quota_manager
from workers.pool import pool_registry

logger = structlog.get_logger(__name__)

heap_queue = HeapPriorityQueue()
fair_queue = WeightedFairQueue(
    model_weights={model: pool.utilization()["capacity"] for model, pool in pool_registry.items()},
    default_tokens=2,
)
_judge = LLMJudge()
_regression_detector = RegressionDetector()
_refresh_s = int(os.getenv("DASHBOARD_REFRESH_S", "2"))

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_api_rpm_limit = int(os.getenv("API_RATE_LIMIT_RPM", "120"))


async def metrics_snapshot_loop(dispatcher_inst: Dispatcher) -> None:
    while True:
        try:
            stream_stats = await redis_streams.stream_depth_stats()
            queue_depth = heap_queue.size() + stream_stats.get("total", 0)
            jobs_by_priority = {str(k): v for k, v in heap_queue.priorities_snapshot().items()}
            if stream_stats.get("high", 0):
                jobs_by_priority["high(1-3)"] = stream_stats["high"]
            if stream_stats.get("normal", 0):
                jobs_by_priority["normal(4-7)"] = stream_stats["normal"]
            if stream_stats.get("low", 0):
                jobs_by_priority["low(8-10)"] = stream_stats["low"]

            dlq_count = dispatcher_inst.dlq.size()
            worker_util = {m: p.utilization()["active"] for m, p in pool_registry.items()}

            lat_data = await postgres.get_latency_percentiles(window="1h")
            lat_p50 = {m: d["p50_ms"] for m, d in lat_data.items() if d.get("p50_ms") is not None}
            lat_p99 = {m: d["p99_ms"] for m, d in lat_data.items() if d.get("p99_ms") is not None}

            raw_lb = await postgres.get_win_rate(window="24h", min_jobs=1)
            leaderboard = [WinRateEntry(**x) for x in raw_lb]

            raw_alerts = await postgres.get_alerts(limit=5)
            recent_alerts = []
            for a in raw_alerts:
                w_avg = float(a["window_avg"])
                delta = float(a["delta"])
                recent_alerts.append(
                    Alert(
                        alert_id=str(a["alert_id"]),
                        model=a["model"],
                        category=a.get("category") or "general",
                        metric=a["metric"],
                        window_avg=w_avg,
                        current_val=float(a["current_val"]),
                        delta=delta,
                        delta_pct=round((delta / w_avg * 100), 2) if w_avg > 0 else 0.0,
                        severity=a.get("severity") or "warning",
                        job_id=str(a["job_id"]) if a.get("job_id") else None,
                        fired_at=a["fired_at"],
                    )
                )

            snapshot = MetricsSnapshot(
                ts=datetime.now(timezone.utc),
                queue_depth=queue_depth,
                worker_utilization=worker_util,
                jobs_by_priority=jobs_by_priority,
                dead_letter_count=dlq_count,
                latency_p50=lat_p50,
                latency_p99=lat_p99,
                recent_alerts=recent_alerts,
                leaderboard=leaderboard,
                quota_status=await quota_manager.status_snapshot_async(),
                recent_events=await get_recent_events(limit=25),
            )
            await redis_client.set_metrics_snapshot(snapshot.model_dump(mode="json"))
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.error("error_in_metrics_snapshot_loop", error=str(exc))

        await asyncio.sleep(_refresh_s)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await postgres.create_pool()
    await postgres.run_migrations()
    try:
        await redis_client.get_client()
    except Exception as exc:
        logger.warning("redis_startup_warning", error=str(exc))

    dispatcher = Dispatcher(
        heap_queue=heap_queue,
        fair_queue=fair_queue,
        judge=_judge,
        regression_detector=_regression_detector,
    )
    app.state.heap_queue = heap_queue
    app.state.fair_queue = fair_queue
    app.state.dispatcher = dispatcher

    embedded_worker = os.getenv("ENABLE_EMBEDDED_WORKER", "true").lower() == "true"
    if embedded_worker:
        await dispatcher.start()

    snapshot_task = asyncio.create_task(metrics_snapshot_loop(dispatcher))
    yield

    snapshot_task.cancel()
    try:
        await snapshot_task
    except asyncio.CancelledError:
        pass

    if embedded_worker:
        await dispatcher.stop(timeout=15.0)
    await postgres.close_pool()
    await redis_client.close_client()


app = FastAPI(
    title="ModelBench — LLM Evaluation & Observability Platform",
    description="Distributed LLM benchmarking, LLM-as-a-judge scoring, regression monitoring, and live worker observability.",
    version="2.0.0",
    lifespan=lifespan,
)

cors_origins = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    if request.method == "OPTIONS":
        return await call_next(request)

    origin = request.headers.get("origin", "")
    cors_headers = (
        {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true"}
        if origin in cors_origins
        else {}
    )

    # Optional Bearer Auth when API_AUTH_TOKEN is configured for mutating live endpoints
    auth_token = os.getenv("API_AUTH_TOKEN", "").strip()
    if auth_token and request.method in ("POST", "DELETE"):
        if request.url.path.startswith("/benchmark") or request.url.path.startswith("/experiments"):
            header = request.headers.get("Authorization", "")
            if header != f"Bearer {auth_token}":
                return JSONResponse(
                    status_code=401,
                    headers=cors_headers,
                    content={"error": "Unauthorized", "message": "Valid Bearer token required.", "status_code": 401},
                )

    # Sliding-window API rate limit per client IP (higher allowance for read/poll GETs)
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket_key = f"{client_ip}:{ 'write' if request.method in ('POST', 'DELETE') else 'read' }"
    limit = _api_rpm_limit if request.method in ("POST", "DELETE") else max(_api_rpm_limit * 5, 600)
    q = _rate_buckets[bucket_key]
    while q and q[0] < now - 60.0:
        q.popleft()
    if len(q) >= limit:
        return JSONResponse(
            status_code=429,
            headers=cors_headers,
            content={"error": "TooManyRequests", "message": "API rate limit exceeded.", "status_code": 429},
        )
    q.append(now)
    return await call_next(request)


app.include_router(benchmark.router, prefix="/benchmark", tags=["benchmark"])
app.include_router(experiments.router, prefix="/experiments", tags=["experiments"])
app.include_router(models.router, tags=["registry"])
app.include_router(demo.router, prefix="/demo", tags=["demo"])
app.include_router(metrics.router, tags=["metrics"])
app.include_router(health.router, tags=["health"])


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": "HTTPException", "message": str(exc.detail), "status_code": exc.status_code},
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"error": "ValidationError", "message": "Invalid request payload.", "status_code": 422},
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error("unhandled_api_error", path=str(request.url.path), error=str(exc))
    return JSONResponse(
        status_code=500,
        content={"error": "InternalServerError", "message": "An unexpected internal error occurred.", "status_code": 500},
    )


@app.websocket("/ws/metrics")
async def websocket_metrics(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            snapshot = await redis_client.get_metrics_snapshot()
            if snapshot is not None:
                await websocket.send_json(snapshot)
            await asyncio.sleep(_refresh_s)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
