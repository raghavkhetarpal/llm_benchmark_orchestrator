"""tests/test_modelbench_core.py — Unit tests for registry, quota manager, OpenRouter guard, datasets, and API."""

from fastapi.testclient import TestClient
import pytest

from api.datasets import parse_uploaded_dataset
from api.main import app
from scheduler.quota_manager import QuotaManager
from scheduler.retry import ExponentialBackoff
from workers.base_worker import WorkerError
from workers.openrouter_worker import OpenRouterWorker
from workers.registry import get_judge_chain, is_model_enabled, list_models


class TestRegistryAndWorkers:
    def test_default_models_are_free_tier(self):
        models = list_models(include_disabled=False)
        assert len(models) >= 8
        assert all(m["free_tier"] is True for m in models)
        assert is_model_enabled("gpt-4o") is False

    def test_judge_chain_order(self):
        chain = get_judge_chain()
        assert chain[0] == "openai/gpt-oss-120b"
        assert "qwen/qwen3.8-27b" in chain

    @pytest.mark.asyncio
    async def test_openrouter_rejects_paid_model(self):
        worker = OpenRouterWorker("openai/gpt-4o", semaphore_limit=1)
        with pytest.raises(WorkerError) as exc:
            await worker.run({"job_id": "j1", "prompt": "hello"})
        assert exc.value.is_retryable is False
        assert exc.value.error_kind == "invalid_model"


class TestQuotaAndRetry:
    def test_quota_manager_rate_limit_cooldown(self):
        qm = QuotaManager()
        ok, _ = qm.can_dispatch("qwen/qwen3.8-27b")
        assert ok is True
        qm.record_rate_limit("qwen/qwen3.8-27b", retry_after_s=10.0, is_daily=False)
        ok2, reason = qm.can_dispatch("qwen/qwen3.8-27b")
        assert ok2 is False
        assert reason is not None and reason.startswith("cooldown_")

    def test_backoff_respects_retry_after(self):
        b = ExponentialBackoff(base=2, max_retries=3, max_delay_s=60.0)
        delay = b.next_delay(attempt=0, retry_after_s=12.0)
        assert delay >= 12.0


class TestDatasetParser:
    def test_parse_csv_and_json(self):
        csv_data = "prompt,category\nWhat is 2+2?,math\nWrite binary search,coding\n"
        items = parse_uploaded_dataset(csv_data)
        assert len(items) == 2
        assert items[0]["category"] == "math"

        json_data = '[{"prompt": "Hello", "category": "general"}]'
        items2 = parse_uploaded_dataset(json_data)
        assert len(items2) == 1
        assert items2[0]["prompt"] == "Hello"


class TestApiRoutesWithoutDb:
    def test_registry_and_demo_endpoints(self):
        client = TestClient(app, raise_server_exceptions=False)
        r_models = client.get("/models")
        assert r_models.status_code == 200
        assert len(r_models.json()["models"]) >= 8

        r_prov = client.get("/providers")
        assert r_prov.status_code == 200

        r_ds = client.get("/datasets")
        assert r_ds.status_code == 200
        datasets = r_ds.json()["datasets"]
        assert len(datasets) == 4
        assert any(d["id"] == "support-regression-5" for d in datasets)

        r_demo = client.get("/demo/overview")
        assert r_demo.status_code == 200
        assert r_demo.json()["mode"] == "demo"
        assert r_demo.json()["is_simulated"] is True
