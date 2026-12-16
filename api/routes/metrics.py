"""
api/routes/metrics.py — Observability, leaderboard, quota, and regression endpoints.
"""

from typing import Optional
import uuid

from fastapi import APIRouter, Depends, Query, Request

from api.schemas import (
    Alert,
    AlertsResponse,
    LatencyResponse,
    LatencyStats,
    QueueResponse,
    WinRateEntry,
    WinRateResponse,
    WorkerUtilization,
)
from db import postgres
from scheduler import redis_streams
from scheduler.dispatcher import get_recent_events
from scheduler.quota_manager import quota_manager
from workers.pool import pool_registry

router = APIRouter()


def get_heap_queue(request: Request):
    return request.app.state.heap_queue


def get_dispatcher(request: Request):
    return getattr(request.app.state, "dispatcher", None)


@router.get("/metrics/overview")
async def get_overview():
    return await postgres.get_overview_stats()


@router.get("/metrics/leaderboard")
async def get_leaderboard(
    window: str = Query(default="7d"),
    category: Optional[str] = Query(default=None),
    experiment_id: Optional[str] = Query(default=None),
):
    exp_uuid = None
    if experiment_id:
        try:
            exp_uuid = uuid.UUID(experiment_id)
        except ValueError:
            exp_uuid = None
    return {
        "window": window,
        "category": category,
        "leaderboard": await postgres.get_leaderboard_stats(
            window=window, category=category, experiment_id=exp_uuid
        ),
    }


@router.get("/metrics/trends")
async def get_score_trends(
    model: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    return {"trends": await postgres.get_score_trends(model=model, category=category, limit=limit)}


@router.get("/metrics/quota")
async def get_quota_status():
    return {"providers": await quota_manager.status_snapshot_async()}


@router.get("/metrics/events")
async def get_lifecycle_events(limit: int = Query(default=30, ge=1, le=100)):
    return {"events": await get_recent_events(limit=limit)}


@router.get("/metrics/dlq")
async def get_dlq_items(dispatcher=Depends(get_dispatcher)):
    if not dispatcher:
        return {"count": 0, "items": []}
    items = await dispatcher.dlq.list_items(limit=50)
    return {"count": len(items), "items": items}


@router.get("/metrics/latency", response_model=LatencyResponse)
async def get_latency(
    model: Optional[str] = Query(default=None),
    window: str = Query(default="1h"),
):
    data = await postgres.get_latency_percentiles(model=model, window=window)
    latency_dict = {
        m: LatencyStats(
            p50_ms=stats["p50_ms"],
            p95_ms=stats.get("p95_ms"),
            p99_ms=stats["p99_ms"],
            sample_count=stats["sample_count"],
        )
        for m, stats in data.items()
    }
    return LatencyResponse(window=window, latency=latency_dict)


@router.get("/metrics/queue", response_model=QueueResponse)
async def get_queue(
    heap_queue=Depends(get_heap_queue),
    dispatcher=Depends(get_dispatcher),
):
    stream_stats = await redis_streams.stream_depth_stats()
    heap_depth = heap_queue.size()
    queue_depth = heap_depth + stream_stats.get("total", 0)

    raw_priorities = heap_queue.priorities_snapshot()
    jobs_by_priority = {str(k): v for k, v in raw_priorities.items()}
    if stream_stats.get("high", 0):
        jobs_by_priority["high(1-3)"] = stream_stats["high"]
    if stream_stats.get("normal", 0):
        jobs_by_priority["normal(4-7)"] = stream_stats["normal"]
    if stream_stats.get("low", 0):
        jobs_by_priority["low(8-10)"] = stream_stats["low"]

    dlq_count = dispatcher.dlq.size() if dispatcher else 0

    worker_util = {}
    for model_id, pool in pool_registry.items():
        u = pool.utilization()
        worker_util[model_id] = WorkerUtilization(
            active=u["active"],
            capacity=u["capacity"],
            utilization_pct=float(u["utilization_pct"]),
        )

    return QueueResponse(
        queue_depth=queue_depth,
        jobs_by_priority=jobs_by_priority,
        dead_letter_count=dlq_count,
        worker_utilization=worker_util,
    )


@router.get("/metrics/win-rate", response_model=WinRateResponse)
async def get_win_rate(
    window: str = Query(default="24h"),
    min_jobs: int = Query(default=1, ge=1),
):
    raw_lb = await postgres.get_win_rate(window=window, min_jobs=min_jobs)
    entries = [WinRateEntry(**item) for item in raw_lb]
    total_jobs = sum(e.wins + e.ties + e.losses for e in entries)
    return WinRateResponse(window=window, total_jobs=total_jobs, leaderboard=entries)


@router.get("/alerts", response_model=AlertsResponse)
async def get_alerts(
    model: Optional[str] = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
):
    raw_alerts = await postgres.get_alerts(model=model, limit=limit)
    formatted = []
    for a in raw_alerts:
        window_avg = float(a["window_avg"])
        delta = float(a["delta"])
        delta_pct = round((delta / window_avg * 100), 2) if window_avg > 0 else 0.0
        formatted.append(
            Alert(
                alert_id=str(a["alert_id"]),
                model=a["model"],
                category=a.get("category") or "general",
                metric=a["metric"],
                window_avg=window_avg,
                current_val=float(a["current_val"]),
                delta=delta,
                delta_pct=delta_pct,
                severity=a.get("severity") or "warning",
                job_id=str(a["job_id"]) if a.get("job_id") else None,
                fired_at=a["fired_at"],
            )
        )
    return AlertsResponse(alerts=formatted)
