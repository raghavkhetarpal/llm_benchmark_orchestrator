"""
api/routes/health.py — Health check endpoint using HealthResponse schema.
"""

from fastapi import APIRouter

from api.schemas import HealthResponse
from db import postgres, redis_client
from workers.pool import pool_registry
from workers.registry import PROVIDER_REGISTRY, MODEL_REGISTRY

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Check PostgreSQL, Redis, and worker pool readiness."""
    pg_status = "disconnected"
    redis_status = "disconnected"

    try:
        pool = await postgres.get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        pg_status = "connected"
    except Exception:
        pg_status = "error"

    try:
        client = await redis_client.get_client()
        await client.ping()
        redis_status = "connected"
    except Exception:
        redis_status = "error"

    worker_pools = {}
    for model_id in pool_registry:
        spec = MODEL_REGISTRY.get(model_id)
        if not spec:
            continue
        prov = PROVIDER_REGISTRY.get(spec.provider)
        if not spec.enabled_by_default:
            worker_pools[model_id] = "disabled_by_default"
        elif prov and prov.has_credentials():
            worker_pools[model_id] = "ready"
        else:
            worker_pools[model_id] = "missing_credentials"

    overall = "ok" if (pg_status == "connected" and redis_status == "connected") else "degraded"
    return HealthResponse(
        status=overall,
        postgres=pg_status,
        redis=redis_status,
        worker_pools=worker_pools,
    )
