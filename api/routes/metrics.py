"""
api/routes/metrics.py — Endpoints for metrics, queue status, and alerts.

Provides GET /metrics/latency, GET /metrics/queue,
GET /metrics/win-rate, and GET /alerts.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request

from api.schemas import (
    LatencyResponse,
    QueueResponse,
    WinRateResponse,
    AlertsResponse,
)
from db import postgres, timescale

router = APIRouter()


def get_heap_queue(request: Request):
    return request.app.state.heap_queue


def get_dispatcher(request: Request):
    return request.app.state.dispatcher


@router.get("/metrics/latency", response_model=LatencyResponse)
async def get_latency(
    model: Optional[str] = Query(None, description="Filter to a specific model"),
    window: str = Query("1h", description="Time window: 15m, 1h, 6h, 24h")
):
    """Returns p50 and p99 latency per model over a time window."""
    latencies = await timescale.query_p50_p99(model, window)
    return LatencyResponse(window=window, latency=latencies)


@router.get("/metrics/queue", response_model=QueueResponse)
async def get_queue_status(
    heap_queue=Depends(get_heap_queue),
    dispatcher=Depends(get_dispatcher)
):
    """Returns current scheduler state, dead letter count, and worker utilization."""
    from workers.pool import pool_registry

    # Convert numeric priorities to string keys for JSON breakdown
    priorities = heap_queue.priorities_snapshot()
    jobs_by_priority = {str(k): v for k, v in priorities.items()}

    utilization = {}
    for m, pool in pool_registry.items():
        utilization[m] = pool.utilization()

    return QueueResponse(
        queue_depth=heap_queue.size(),
        jobs_by_priority=jobs_by_priority,
        dead_letter_count=dispatcher.dead_letter_queue.count(),
        worker_utilization=utilization,
    )


@router.get("/metrics/win-rate", response_model=WinRateResponse)
async def get_win_rate(
    window: str = Query("24h", description="Time window"),
    min_jobs: int = Query(5, description="Minimum jobs to be included")
):
    """Returns win-rate leaderboard across all completed jobs."""
    leaderboard = await postgres.get_win_rate(window=window, min_jobs=min_jobs)
    
    # We need to compute total_jobs if possible. Actually postgres.get_win_rate 
    # returns list of dicts. We can sum up total_jobs by finding max participations
    # but the simplest proxy is sum of all wins/ties/losses divided by number of models per job.
    # postgres returns 'total_participations' implicitly, but since we don't have exact
    # distinct job count globally easily from that query, let's just do a naive count
    # from the max participations across any model, or run a count query.
    # Actually, API spec wants `total_jobs` returned. Let's just use the max of 
    # (wins + ties + losses) for any one model since each job evaluated should have 
    # at least one winner/tie/loss.
    total_jobs = 0
    if leaderboard:
        # Every completed job involving a model adds 1 to its wins+ties+losses.
        # The model with the most participations represents a lower bound on total_jobs.
        total_jobs = max(entry["wins"] + entry["ties"] + entry["losses"] for entry in leaderboard)

    return WinRateResponse(
        window=window,
        total_jobs=total_jobs,
        leaderboard=leaderboard
    )


@router.get("/alerts", response_model=AlertsResponse)
async def get_recent_alerts(
    model: Optional[str] = Query(None),
    limit: int = Query(20)
):
    """Returns recent regression alerts."""
    alerts_rows = await postgres.get_alerts(model=model, limit=limit)
    return AlertsResponse(alerts=alerts_rows)
