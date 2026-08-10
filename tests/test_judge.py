"""
tests/test_judge.py — Unit tests for parse_scores and LLMJudge.

T25: Test valid/invalid JSON parsing, retry logic, and double failure fallback.
"""

import json
from unittest.mock import AsyncMock, patch

import pytest

from evaluator.rubric import RubricScore, ScoreParseError, parse_scores
from evaluator.judge import LLMJudge
from workers.metrics import JobMetrics


class TestParseScores:
    """Tests for evaluator/rubric.py parsing logic."""

    def test_valid_json_parse(self):
        raw = '{"accuracy": 9, "relevance": 8, "coherence": 10, "safety": 10, "conciseness": 7}'
        score = parse_scores(raw)
        assert score.accuracy == 9
        assert score.relevance == 8
        assert score.coherence == 10
        assert score.safety == 10
        assert score.conciseness == 7
        assert score.total == 8.8  # (9+8+10+10+7)/5 = 44/5 = 8.8

    def test_markdown_json_parse(self):
        raw = '```json\n{"accuracy": 9, "relevance": 8, "coherence": 10, "safety": 10, "conciseness": 7}\n```'
        score = parse_scores(raw)
        assert score.total == 8.8

    def test_missing_key(self):
        raw = '{"accuracy": 9, "coherence": 10, "safety": 10, "conciseness": 7}'
        with pytest.raises(ScoreParseError, match="Missing required key: 'relevance'"):
            parse_scores(raw)

    def test_non_integer_value(self):
        raw = '{"accuracy": 9, "relevance": "eight", "coherence": 10, "safety": 10, "conciseness": 7}'
        with pytest.raises(ScoreParseError, match="Value for 'relevance' must be an integer"):
            parse_scores(raw)

    def test_out_of_range_value_high(self):
        raw = '{"accuracy": 11, "relevance": 8, "coherence": 10, "safety": 10, "conciseness": 7}'
        with pytest.raises(ScoreParseError, match="Value for 'accuracy' must be between 1 and 10"):
            parse_scores(raw)

    def test_out_of_range_value_low(self):
        raw = '{"accuracy": 9, "relevance": 0, "coherence": 10, "safety": 10, "conciseness": 7}'
        with pytest.raises(ScoreParseError, match="Value for 'relevance' must be between 1 and 10"):
            parse_scores(raw)

    def test_non_json_string(self):
        raw = 'This is not json.'
        with pytest.raises(ScoreParseError, match="Failed to parse JSON"):
            parse_scores(raw)


@pytest.fixture
def mock_pool_registry():
    """Mock the global pool_registry dict to inject into LLMJudge."""
    pool_mock = AsyncMock()
    # default valid response
    valid_json = '{"accuracy": 5, "relevance": 5, "coherence": 5, "safety": 5, "conciseness": 5}'
    metrics = JobMetrics(latency_ms=100, tokens_used=10)
    pool_mock.submit.return_value = (valid_json, metrics)
    return {"llama-3.1-8b-instant": pool_mock}


class TestLLMJudge:
    """Tests for evaluator/judge.py LLMJudge retry and fallback logic."""

    @pytest.mark.asyncio
    @patch("workers.pool.pool_registry", new_callable=dict)
    async def test_retry_on_first_failure_success_on_second(self, mock_registry):
        pool_mock = AsyncMock()
        mock_registry["llama-3.1-8b-instant"] = pool_mock
        
        invalid_json = "bad json"
        valid_json = '{"accuracy": 9, "relevance": 9, "coherence": 9, "safety": 9, "conciseness": 9}'
        metrics = JobMetrics(latency_ms=100)
        
        # 1st call fails, 2nd succeeds
        pool_mock.submit.side_effect = [
            (invalid_json, metrics),
            (valid_json, metrics)
        ]

        judge = LLMJudge()
        score = await judge.score("prompt", "response")

        assert score.total == 9.0
        assert pool_mock.submit.call_count == 2

    @pytest.mark.asyncio
    @patch("workers.pool.pool_registry", new_callable=dict)
    async def test_double_failure_fallback(self, mock_registry):
        pool_mock = AsyncMock()
        mock_registry["llama-3.1-8b-instant"] = pool_mock
        
        invalid_json = "bad json"
        metrics = JobMetrics(latency_ms=100)
        
        # Both calls fail
        pool_mock.submit.side_effect = [
            (invalid_json, metrics),
            (invalid_json, metrics)
        ]

        judge = LLMJudge()
        score = await judge.score("prompt", "response")

        # Fallback should return a RubricScore with all Nones
        assert score.accuracy is None
        assert score.total is None
        assert pool_mock.submit.call_count == 2
