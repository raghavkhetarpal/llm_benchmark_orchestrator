"""tests/test_fair_queue.py — Unit tests for WeightedFairQueue."""

from scheduler.fair_queue import WeightedFairQueue


class TestWeightedFairQueue:
    def test_can_dispatch_and_consume(self):
        fq = WeightedFairQueue(model_weights={"m1": 2, "m2": 1}, default_tokens=0)
        assert fq.can_dispatch("m1") is True
        fq.consume("m1")
        assert fq.can_dispatch("m1") is True
        fq.consume("m1")
        assert fq.can_dispatch("m1") is False

    def test_refill_restores_capacity(self):
        fq = WeightedFairQueue(model_weights={"m1": 3}, default_tokens=0)
        for _ in range(3):
            fq.consume("m1")
        assert fq.can_dispatch("m1") is False
        fq.refill()
        assert fq.can_dispatch("m1") is True
        assert fq.get_tokens("m1") == 3

    def test_unknown_model_uses_default_tokens(self):
        fq = WeightedFairQueue(model_weights={"m1": 2}, default_tokens=1)
        assert fq.can_dispatch("unknown") is True
        fq.consume("unknown")
        assert fq.can_dispatch("unknown") is False
