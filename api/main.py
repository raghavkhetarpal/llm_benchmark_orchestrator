"""
api/main.py — FastAPI application entrypoint.

Provides the lifespan context manager, background tasks, WebSocket endpoint,
and exception handlers.
"""

import logging
import asyncio
import sys
from dotenv import load_dotenv
load_dotenv()

import structlog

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

logging.basicConfig(
    format="%(message)s",
    stream=sys.stdout,
    level=logging.INFO,
)

logger = structlog.get_logger(__name__)
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.routes import benchmark, metrics, health
from db.postgres import create_pool, run_migrations
from db.redis_client import get_client, set_metrics_snapshot, get_metrics_snapshot
from scheduler.heap_queue import HeapPriorityQueue
from scheduler.fair_queue import WeightedFairQueue
from scheduler.dispatcher import Dispatcher
from workers.pool import pool_registry


# Global instances for lifespan
heap_queue = HeapPriorityQueue()
from workers.pool import pool_registry

from evaluator.judge import LLMJudge
from evaluator.regression import RegressionDetector

fair_queue = WeightedFairQueue(
    model_weights={
        model: pool.utilization()["capacity"]
        for model, pool in pool_registry.items()
    },
    default_tokens=0
)
dispatcher = None

# Shared instances — created once, passed to the dispatcher
_judge = LLMJudge()  # uses default model (llama-3.1-8b-instant)
_regression_detector = RegressionDetector(window=10, threshold=0.10)

async def metrics_snapshot_loop():
    """Background task to take a snapshot of system metrics every 2 seconds."""
    from db.postgres import get_latency_percentiles, get_win_rate, get_alerts
    from api.schemas import MetricsSnapshot
    from datetime import datetime, timezone
    
    while True:
        try:
            # Gather metrics
            priorities = heap_queue.priorities_snapshot()
            jobs_by_priority = {str(k): v for k, v in priorities.items()}
            
            utilization = {}
            for m, pool in pool_registry.items():
                util_data = pool.utilization()
                utilization[m] = util_data.get("utilization_pct", 0)

            # Fetch latency
            try:
                latency_data = await get_latency_percentiles()
                p50 = {m: v["p50_ms"] for m, v in latency_data.items() if v.get("p50_ms") is not None}
                p99 = {m: v["p99_ms"] for m, v in latency_data.items() if v.get("p99_ms") is not None}
            except Exception as e:
                logger.error("error_fetching_latency", error=str(e))
                p50, p99 = {}, {}

            # Fetch leaderboard
            try:
                leaderboard = await get_win_rate()
            except Exception as e:
                logger.error("error_fetching_win_rate", error=str(e))
                leaderboard = []

            # Fetch alerts
            try:
                alerts_raw = await get_alerts()
                alerts = []
                for a in alerts_raw:
                    if "delta_pct" not in a:
                        window_avg = a.get("window_avg", 0)
                        a["delta_pct"] = (float(a["delta"]) / float(window_avg) * 100.0) if window_avg else 0.0
                    a["alert_id"] = str(a["alert_id"])
                    alerts.append(a)
            except Exception as e:
                logger.error("error_fetching_alerts", error=str(e))
                alerts = []

            snapshot_model = MetricsSnapshot(
                ts=datetime.now(timezone.utc),
                queue_depth=heap_queue.size(),
                jobs_by_priority=jobs_by_priority,
                dead_letter_count=dispatcher.dead_letter_queue.count() if dispatcher else 0,
                worker_utilization=utilization,
                latency_p50=p50,
                latency_p99=p99,
                recent_alerts=alerts,
                leaderboard=leaderboard
            )
            
            await set_metrics_snapshot(snapshot_model.model_dump(mode="json"))
        except Exception as e:
            logger.error("error_in_metrics_snapshot_loop", error=str(e))
            
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global dispatcher
    
    # 1. DB & Redis Setup
    await run_migrations()
    await create_pool()
    await get_client()
    
    # 2. Attach global state
    app.state.heap_queue = heap_queue
    dispatcher = Dispatcher(
        heap_queue, fair_queue,
        judge=_judge,
        regression_detector=_regression_detector,
    )
    app.state.dispatcher = dispatcher
    
    # 3. Start background tasks
    dispatch_task = dispatcher.start()
    metrics_task = asyncio.create_task(metrics_snapshot_loop())
    
    yield
    
    # 4. Graceful shutdown
    logger.info("Initiating graceful shutdown...")
    if dispatcher is not None:
        await dispatcher.stop(timeout=15.0)

    metrics_task.cancel()
    try:
        await metrics_task
    except asyncio.CancelledError:
        pass

    from db.postgres import close_pool
    from db.redis_client import close_client
    
    await close_pool()
    await close_client()
    logger.info("Graceful shutdown complete.")


app = FastAPI(title="Distributed LLM Benchmark Orchestrator", lifespan=lifespan)

# Mount Routers
app.include_router(benchmark.router, prefix="/benchmark", tags=["benchmark"])
app.include_router(metrics.router, tags=["metrics"])
app.include_router(health.router, tags=["health"])

# Global exception handlers for API_SPEC.md error envelope format
@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": exc.__class__.__name__,
            "message": str(exc.detail),
            "status_code": exc.status_code
        }
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request, exc):
    return JSONResponse(
        status_code=422,
        content={
            "error": "RequestValidationError",
            "message": str(exc.errors()),
            "status_code": 422
        }
    )

@app.exception_handler(Exception)
async def general_exception_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={
            "error": exc.__class__.__name__,
            "message": str(exc),
            "status_code": 500
        }
    )


@app.websocket("/ws/metrics")
async def websocket_metrics(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            snapshot = await get_metrics_snapshot()
            if snapshot:
                await websocket.send_json(snapshot)
            await asyncio.sleep(2)
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected gracefully.")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        try:
            await websocket.close()
        except:
            pass
