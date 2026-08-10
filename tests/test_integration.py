import asyncio
import os
import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from datetime import timedelta

from api.main import app, lifespan
from db.postgres import get_pool

# Use a reasonably fast model for integration testing to avoid long test runs
TEST_MODEL = "llama-3.1-8b-instant"
TEST_PROMPT = "This is an integration test. Reply with 'OK'."

import subprocess
import time
import httpx
from db.postgres import get_pool, close_pool
from dotenv import load_dotenv

load_dotenv()

# Use a reasonably fast model for integration testing to avoid long test runs
TEST_MODEL = "llama-3.1-8b-instant"
TEST_PROMPT = "This is an integration test. Reply with 'OK'."

import asyncpg

@pytest.fixture(scope="module", autouse=True)
def run_server():
    server_process = subprocess.Popen(
        ["uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", "8001", "--env-file", ".env"],
        env=os.environ.copy()
    )
    # Wait for server to start
    for _ in range(30):
        try:
            httpx.get("http://127.0.0.1:8001/health/live")
            break
        except httpx.ConnectError:
            time.sleep(1)
    else:
        server_process.terminate()
        raise RuntimeError("Server failed to start in time.")
    yield
    # Graceful shutdown (SIGTERM)
    server_process.terminate()
    server_process.wait(timeout=10)

async def wait_for_job(client: AsyncClient, job_id: str, timeout: int = 45) -> dict:
    """Poll the API until the job reaches a terminal state."""
    for _ in range(timeout * 2):
        response = await client.get(f"/benchmark/{job_id}")
        assert response.status_code == 200
        data = response.json()
        if data["status"] in ("done", "failed", "completed_with_errors"):
            return data
        await asyncio.sleep(0.5)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout}s.")

@pytest.mark.asyncio
async def test_single_model_success():
    """T37 (a) Single-model job success."""
    async with AsyncClient(base_url="http://127.0.0.1:8001") as client:
        # Submit
        payload = {
            "prompt": TEST_PROMPT,
            "models": [TEST_MODEL],
            "priority": 5
        }
        res = await client.post("/benchmark/run", json=payload)
        assert res.status_code == 202
        job_id = res.json()["job_id"]
        
        # Poll
        final_job = await wait_for_job(client, job_id)
        assert final_job["status"] == "done"
        assert final_job["winner"] == TEST_MODEL
        assert len(final_job["results"]) == 1
        
        # Verify DB
        conn = await asyncpg.connect(os.environ["POSTGRES_DSN"])
        try:
            job_row = await conn.fetchrow("SELECT * FROM jobs WHERE job_id = $1", uuid.UUID(job_id))
            assert job_row["status"] == "done"
            
            results = await conn.fetch("SELECT * FROM results WHERE job_id = $1", uuid.UUID(job_id))
            assert len(results) == 1
            res_id = results[0]["result_id"]
            
            scores = await conn.fetch("SELECT * FROM scores WHERE result_id = $1", res_id)
            assert len(scores) == 1
            assert scores[0]["accuracy"] is not None
        finally:
            await conn.close()

@pytest.mark.asyncio
async def test_multi_model_success():
    """T37 (b) Multi-model job success."""
    async with AsyncClient(base_url="http://127.0.0.1:8001") as client:
        # Submit
        payload = {
            "prompt": TEST_PROMPT,
            "models": [TEST_MODEL, "llama-3.3-70b-versatile"], # Two distinct valid models
            "priority": 5
        }
        res = await client.post("/benchmark/run", json=payload)
        assert res.status_code == 202
        job_id = res.json()["job_id"]
        
        # Poll
        final_job = await wait_for_job(client, job_id, timeout=60)
        assert final_job["status"] == "done"
        assert len(final_job["results"]) == 2
        
        # Verify DB
        conn = await asyncpg.connect(os.environ["POSTGRES_DSN"])
        try:
            results = await conn.fetch("SELECT * FROM results WHERE job_id = $1", uuid.UUID(job_id))
            assert len(results) == 2
            for r in results:
                scores = await conn.fetchval("SELECT COUNT(*) FROM scores WHERE result_id = $1", r["result_id"])
                assert scores == 1
        finally:
            await conn.close()

@pytest.mark.asyncio
async def test_partial_failure():
    """T37 (c) Partial failure (completed_with_errors)."""
    async with AsyncClient(base_url="http://127.0.0.1:8001") as client:
        # Submit
        payload = {
            "prompt": TEST_PROMPT,
            "models": [TEST_MODEL, "fake-model-123"],
            "priority": 5
        }
        res = await client.post("/benchmark/run", json=payload)
        assert res.status_code == 202
        job_id = res.json()["job_id"]
        
        # Poll
        final_job = await wait_for_job(client, job_id, timeout=60)
        assert final_job["status"] == "completed_with_errors"
        assert len(final_job["results"]) == 2
        
        # Check that the real model has scores and the fake model doesn't
        results = {r["model"]: r for r in final_job["results"]}
        assert results[TEST_MODEL]["scores"]["total"] is not None
        assert results["fake-model-123"]["scores"]["total"] is None
        
        # Verify DB
        conn = await asyncpg.connect(os.environ["POSTGRES_DSN"])
        try:
            job_row = await conn.fetchrow("SELECT status FROM jobs WHERE job_id = $1", uuid.UUID(job_id))
            assert job_row["status"] == "completed_with_errors"
            
            db_results = await conn.fetch("SELECT model, result_id FROM results WHERE job_id = $1", uuid.UUID(job_id))
            assert len(db_results) == 2
        finally:
            await conn.close()

@pytest.mark.asyncio
async def test_full_failure():
    """T37 (d) Full failure (all models DLQ)."""
    async with AsyncClient(base_url="http://127.0.0.1:8001") as client:
        # Submit
        payload = {
            "prompt": TEST_PROMPT,
            "models": ["fake-model-A", "fake-model-B"],
            "priority": 5
        }
        res = await client.post("/benchmark/run", json=payload)
        assert res.status_code == 202
        job_id = res.json()["job_id"]
        
        # Poll
        final_job = await wait_for_job(client, job_id, timeout=60)
        assert final_job["status"] == "completed_with_errors"
        assert final_job["winner"] == "none"
        
        # Verify DB
        conn = await asyncpg.connect(os.environ["POSTGRES_DSN"])
        try:
            db_results = await conn.fetch("SELECT model, result_id FROM results WHERE job_id = $1", uuid.UUID(job_id))
            assert len(db_results) == 2
            for r in db_results:
                assert r["model"] in ("fake-model-A", "fake-model-B")
        finally:
            await conn.close()
