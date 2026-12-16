"""
api/routes/demo.py — Read-only Interactive Demo Mode endpoints.

Completely isolated from live DB writes and external LLM API calls.
"""

from fastapi import APIRouter

from api.demo_data import (
    DEMO_ALERTS,
    DEMO_EVENTS,
    DEMO_EXPERIMENTS,
    DEMO_JOBS,
    DEMO_LEADERBOARD,
    get_demo_overview,
)

router = APIRouter()


@router.get("/overview")
async def demo_overview():
    return get_demo_overview()


@router.get("/jobs")
async def demo_jobs():
    return {"mode": "demo", "is_simulated": True, "jobs": DEMO_JOBS}


@router.get("/experiments")
async def demo_experiments():
    return {"mode": "demo", "is_simulated": True, "experiments": DEMO_EXPERIMENTS}


@router.get("/leaderboard")
async def demo_leaderboard():
    return {"mode": "demo", "is_simulated": True, "leaderboard": DEMO_LEADERBOARD}


@router.get("/alerts")
async def demo_alerts():
    return {"mode": "demo", "is_simulated": True, "alerts": DEMO_ALERTS}


@router.get("/events")
async def demo_events():
    return {"mode": "demo", "is_simulated": True, "events": DEMO_EVENTS}
