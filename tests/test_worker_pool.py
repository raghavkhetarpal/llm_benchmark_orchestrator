"""
tests/test_worker_pool.py — Integration tests for WorkerPool.

T21: Submit 10 jobs to 3 pools simultaneously via asyncio.gather(),
mock all three LLM SDK clients so no real API calls are made.
Assert all 10 complete with non-null JobMetrics.latency_ms.
Assert pool.utilization() returns 0 active after all jobs complete.
"""

import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from workers.metrics import JobMetrics
from workers.base_worker import WorkerError
from workers.pool import WorkerPool
from workers.groq_worker import GroqWorker
from workers.openai_worker import OpenAIWorker
from workers.gemini_worker import GeminiWorker


# ---------------------------------------------------------------------------
# Mock response factories
# ---------------------------------------------------------------------------

def _make_mock_groq_response(content: str = "mock groq response", tokens: int = 50):
    """Create a mock Groq chat completion response."""
    msg = MagicMock()
    msg.content = content

    choice = MagicMock()
    choice.message = msg

    usage = MagicMock()
    usage.total_tokens = tokens

    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    return response


def _make_mock_openai_response(content: str = "mock openai response", tokens: int = 75):
    """Create a mock OpenAI chat completion response."""
    msg = MagicMock()
    msg.content = content

    choice = MagicMock()
    choice.message = msg

    usage = MagicMock()
    usage.total_tokens = tokens

    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    return response


def _make_mock_gemini_response(content: str = "mock gemini response", tokens: int = 60):
    """Create a mock Gemini generate_content response."""
    usage = MagicMock()
    usage.total_token_count = tokens

    response = MagicMock()
    response.text = content
    response.usage_metadata = usage
    return response


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_job(index: int = 0) -> dict:
    """Create a test job dict."""
    return {
        "job_id": str(uuid.uuid4()),
        "prompt": f"Test prompt number {index}",
        "models": ["llama-3.1-8b-instant"],
        "priority": 5,
        "retry_count": 0,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestWorkerPool:
    """Tests for WorkerPool with mocked SDK clients."""

    @pytest.mark.asyncio
    async def test_groq_pool_submit(self):
        """GroqWorker pool processes a job and returns metrics."""
        pool = WorkerPool(GroqWorker, "llama-3.1-8b-instant", concurrency=5)
        job = _make_job()

        mock_response = _make_mock_groq_response()
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

        pool.worker._client = mock_client

        text, metrics = await pool.submit(job)

        assert text == "mock groq response"
        assert metrics.latency_ms is not None
        assert metrics.latency_ms >= 0
        assert metrics.tokens_used == 50
        assert metrics.model == "llama-3.1-8b-instant"
        assert pool.utilization()["active"] == 0

    @pytest.mark.asyncio
    async def test_openai_pool_submit(self):
        """OpenAIWorker pool processes a job when allow_paid=True and returns metrics."""
        pool = WorkerPool(OpenAIWorker, "gpt-4o", concurrency=5)
        job = _make_job()
        job["allow_paid"] = True

        mock_response = _make_mock_openai_response()
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(return_value=mock_response)

        pool.worker._client = mock_client

        text, metrics = await pool.submit(job)

        assert text == "mock openai response"
        assert metrics.latency_ms is not None
        assert metrics.tokens_used == 75
        assert metrics.model == "gpt-4o"
        assert pool.utilization()["active"] == 0

    @pytest.mark.asyncio
    async def test_gemini_pool_submit(self):
        """GeminiWorker pool processes a job and returns metrics."""
        pool = WorkerPool(GeminiWorker, "gemini-3.5-flash", concurrency=5)
        job = _make_job()

        mock_response = _make_mock_gemini_response()

        # Gemini uses new async google.genai SDK
        mock_client = MagicMock()
        mock_client.aio.models.generate_content = AsyncMock(return_value=mock_response)

        pool.worker._client = mock_client

        text, metrics = await pool.submit(job)

        assert text == "mock gemini response"
        assert metrics.latency_ms is not None
        assert metrics.tokens_used == 60
        assert metrics.model == "gemini-3.5-flash"
        assert pool.utilization()["active"] == 0

    @pytest.mark.asyncio
    async def test_submit_10_jobs_to_3_pools_simultaneously(self):
        """
        T21 core test: submit 10 jobs to 3 pools via asyncio.gather().
        Assert all complete with non-null latency_ms and 0 active after.
        """
        # Create 3 pools
        groq_pool = WorkerPool(GroqWorker, "llama-3.1-8b-instant", concurrency=5)
        openai_pool = WorkerPool(OpenAIWorker, "gpt-4o", concurrency=5)
        gemini_pool = WorkerPool(GeminiWorker, "gemini-3.5-flash", concurrency=5)

        # Mock Groq client
        mock_groq_resp = _make_mock_groq_response()
        mock_groq_client = AsyncMock()
        mock_groq_client.chat.completions.create = AsyncMock(return_value=mock_groq_resp)
        groq_pool.worker._client = mock_groq_client

        # Mock OpenAI client
        mock_openai_resp = _make_mock_openai_response()
        mock_openai_client = AsyncMock()
        mock_openai_client.chat.completions.create = AsyncMock(return_value=mock_openai_resp)
        openai_pool.worker._client = mock_openai_client

        # Mock Gemini client
        mock_gemini_resp = _make_mock_gemini_response()
        mock_gemini_client = MagicMock()
        mock_gemini_client.aio.models.generate_content = AsyncMock(return_value=mock_gemini_resp)
        gemini_pool.worker._client = mock_gemini_client

        pools = [groq_pool, openai_pool, gemini_pool]

        # Create 10 jobs — distribute across pools (round-robin)
        tasks = []
        for i in range(10):
            job = _make_job(i)
            job["allow_paid"] = True
            pool = pools[i % 3]
            tasks.append(pool.submit(job))

        # Submit all 10 simultaneously
        results = await asyncio.gather(*tasks)

        # Assert all 10 completed with non-null latency
        assert len(results) == 10
        for text, metrics in results:
            assert text is not None
            assert len(text) > 0
            assert metrics.latency_ms is not None
            assert metrics.latency_ms >= 0
            assert metrics.tokens_used is not None

        # Assert 0 active after all complete
        for pool in pools:
            util = pool.utilization()
            assert util["active"] == 0, (
                f"Pool {pool.model_id} still has {util['active']} active"
            )

    @pytest.mark.asyncio
    async def test_worker_error_propagates(self):
        """WorkerError from a failed API call propagates through the pool."""
        pool = WorkerPool(GroqWorker, "llama-3.1-8b-instant", concurrency=5)
        job = _make_job()

        # Mock client that raises an exception
        mock_client = AsyncMock()
        mock_client.chat.completions.create = AsyncMock(
            side_effect=Exception("API rate limit exceeded")
        )
        pool.worker._client = mock_client

        with pytest.raises(WorkerError, match="API rate limit exceeded"):
            await pool.submit(job)

        # Active count should still be 0 after failure
        assert pool.utilization()["active"] == 0

    @pytest.mark.asyncio
    async def test_utilization_during_execution(self):
        """Active count increments during execution and decrements after."""
        pool = WorkerPool(GroqWorker, "llama-3.1-8b-instant", concurrency=5)

        # Create a mock that sleeps to simulate latency
        async def slow_create(**kwargs):
            await asyncio.sleep(0.1)
            return _make_mock_groq_response()

        mock_client = AsyncMock()
        mock_client.chat.completions.create = slow_create
        pool.worker._client = mock_client

        # Before submission
        assert pool.utilization()["active"] == 0

        # Submit but don't await yet
        job = _make_job()
        task = asyncio.create_task(pool.submit(job))

        # Give it a moment to start
        await asyncio.sleep(0.02)
        assert pool.utilization()["active"] == 1

        # Wait for completion
        await task
        assert pool.utilization()["active"] == 0

    def test_utilization_shape(self):
        """utilization() returns correct dict shape."""
        pool = WorkerPool(GroqWorker, "llama-3.1-8b-instant", concurrency=10)
        util = pool.utilization()

        assert "active" in util
        assert "capacity" in util
        assert "utilization_pct" in util
        assert util["active"] == 0
        assert util["capacity"] == 10
        assert util["utilization_pct"] == 0

    def test_job_metrics_to_dict(self):
        """JobMetrics.to_dict() returns a complete plain dict."""
        m = JobMetrics(
            job_id="test-id",
            model="gpt-4o",
            latency_ms=1200,
            ttft_ms=150,
            tokens_used=312,
            retry_count=1,
            error=None,
        )
        d = m.to_dict()

        assert d["job_id"] == "test-id"
        assert d["model"] == "gpt-4o"
        assert d["latency_ms"] == 1200
        assert d["ttft_ms"] == 150
        assert d["tokens_used"] == 312
        assert d["retry_count"] == 1
        assert d["error"] is None
