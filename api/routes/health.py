"""
api/routes/health.py — Health check endpoint.

Provides GET /health.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from db import postgres, redis_client

router = APIRouter()


@router.get("/health")
async def health_check():
    """
    Check the health of the PostgreSQL and Redis connections.
    Always returns 200 OK with the statuses to prevent load balancer dropping.
    """
    pg_status = "error: unknown"
    redis_status = "error: unknown"

    # Check PostgreSQL
    try:
        pool = await postgres.get_pool()
        async with pool.acquire() as conn:
            await conn.execute("SELECT 1")
        pg_status = "connected"
    except Exception as e:
        pg_status = f"error: {str(e)}"

    # Check Redis
    try:
        client = await redis_client.get_client()
        await client.ping()
        redis_status = "connected"
    except Exception as e:
        redis_status = f"error: {str(e)}"

    return JSONResponse(
        status_code=200,
        content={
            "postgres": pg_status,
            "redis": redis_status,
        }
    )
