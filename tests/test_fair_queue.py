"""tests/test_fair_queue.py — Unit tests for WeightedFairQueue."""

from scheduler.fair_queue import (
    DeficitRoundRobinScheduler,
    WeightedFairQueue,
    jains_fairness_index,
    max_min_ratio,
)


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


class TestDeficitRoundRobinAndMetrics:
    def test_jains_fairness_index_and_max_min(self):
        assert jains_fairness_index([10.0, 10.0, 10.0]) == 1.0
        assert max_min_ratio([10.0, 10.0]) == 1.0
        unequal = jains_fairness_index([100.0, 1.0])
        assert 0.5 < unequal < 0.55
        assert max_min_ratio([100.0, 1.0]) == 0.01

    def test_drr_prevents_heavy_queue_starving_light_queue(self):
        drr = DeficitRoundRobinScheduler(default_quantum=4.0, max_deficit=16.0)
        # Heavy tenant enqueues 4 expensive 8-unit jobs; light tenant enqueues 4 cheap 1-unit jobs
        for i in range(4):
            drr.enqueue("heavy", {"id": f"h{i}"}, cost=8.0)
            drr.enqueue("light", {"id": f"l{i}"}, cost=1.0)

        order = []
        while drr.total_queued() > 0:
            res = drr.dequeue_next()
            if res is None:
                break
            key, item, _cost = res
            order.append((key, item["id"]))

        assert len(order) == 8
        # Light queue finishes without waiting behind all 4 heavy jobs
        light_positions = [idx for idx, (k, _) in enumerate(order) if k == "light"]
        assert max(light_positions) < 6
        served = drr.served_summary()
        assert served["light"] == 4.0
        assert served["heavy"] == 32.0
