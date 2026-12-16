"""
scheduler/fair_queue.py — WeightedFairQueue: token bucket per model.

Prevents any single model from monopolizing workers when multiple models
share the queue. The dispatcher calls can_dispatch() before routing a job,
and consume() after dispatching. refill() is called on a time interval by
the dispatcher — there is no auto-refill inside can_dispatch().
"""

import collections
import threading
from typing import Any, Optional


class WeightedFairQueue:
    """
    Token-bucket–based fair queuing across model worker pools.

    Each model gets a configurable number of tokens per refill cycle.
    A model can only be dispatched to if it has tokens remaining.
    This ensures that a burst of jobs for one model doesn't starve
    other models' workers.
    """

    def __init__(
        self,
        model_weights: Optional[dict[str, int]] = None,
        default_tokens: int = 10,
    ) -> None:
        """
        Initialize the fair queue with per-model token capacities.

        Args:
            model_weights: Dict mapping model_id to max tokens per cycle.
                          If None, all models get default_tokens.
            default_tokens: Default token count for unregistered models.
        """
        self._model_weights = model_weights or {}
        self._default_tokens = default_tokens
        self._tokens: dict[str, int] = {}
        self._lock = threading.Lock()

        # Initialize known models
        for model, capacity in self._model_weights.items():
            self._tokens[model] = capacity

    def register_model(self, model: str, max_tokens: Optional[int] = None) -> None:
        """
        Register a model with its token capacity.

        Args:
            model: Model identifier (e.g. 'gpt-4o').
            max_tokens: Max tokens per refill cycle. Uses default if None.
        """
        capacity = max_tokens if max_tokens is not None else self._default_tokens
        with self._lock:
            self._model_weights[model] = capacity
            self._tokens[model] = capacity

    def can_dispatch(self, model: str) -> bool:
        """
        Check if a model has tokens available for dispatch.

        Returns True if the model has > 0 tokens remaining.
        Does NOT auto-refill — refill() must be called externally.

        Args:
            model: Model identifier.

        Returns:
            True if tokens > 0 for this model.
        """
        with self._lock:
            return self._tokens.get(model, self._default_tokens) > 0

    def consume(self, model: str) -> None:
        """
        Decrement the token count for a model after dispatching a job.

        If the model is not yet tracked, it is initialized with
        default_tokens and then decremented.

        Args:
            model: Model identifier.
        """
        with self._lock:
            if model not in self._tokens:
                self._tokens[model] = self._default_tokens
            self._tokens[model] = max(0, self._tokens[model] - 1)

    def refill(self) -> None:
        """
        Reset all model token buckets to their configured maximum.

        Called by the dispatcher on a time interval — NOT called
        automatically inside can_dispatch() or consume().
        """
        with self._lock:
            for model in self._tokens:
                capacity = self._model_weights.get(model, self._default_tokens)
                self._tokens[model] = capacity

    def get_tokens(self, model: str) -> int:
        """Return remaining tokens for a model."""
        with self._lock:
            return self._tokens.get(model, self._default_tokens)


def jains_fairness_index(values: list[float]) -> float:
    """
    Compute Jain's Fairness Index over non-negative service/throughput values.
    Returns 1.0 when all queues receive equal share, approaching 1/n under total starvation.
    """
    if not values:
        return 1.0
    total = sum(values)
    sq_sum = sum(v * v for v in values)
    if sq_sum == 0.0:
        return 1.0
    return round((total * total) / (len(values) * sq_sum), 4)


def max_min_ratio(values: list[float]) -> float:
    """Return min(values) / max(values) in [0.0, 1.0], or 1.0 if max == 0."""
    if not values:
        return 1.0
    mx = max(values)
    if mx <= 0.0:
        return 1.0
    return round(min(values) / mx, 4)


class DeficitRoundRobinScheduler:
    """
    Deficit Round Robin (DRR) scheduler for heterogeneous-cost LLM jobs.

    Fairness unit: normalized token/service cost (`max(1.0, estimated_tokens / 100.0)`).
    Each active queue (keyed by model or tenant) accumulates `quantum` credits per
    round and can dispatch head-of-line work whenever `deficit >= cost`.
    """

    def __init__(
        self,
        default_quantum: float = 4.0,
        quanta: Optional[dict[str, float]] = None,
        max_deficit: float = 20.0,
    ) -> None:
        self._default_quantum = default_quantum
        self._quanta = dict(quanta or {})
        self._max_deficit = max_deficit
        self._queues: dict[str, collections.deque[tuple[dict[str, Any], float]]] = {}
        self._deficits: dict[str, float] = {}
        self._active_order: collections.deque[str] = collections.deque()
        self._served_cost: dict[str, float] = collections.defaultdict(float)
        self._lock = threading.Lock()

    def enqueue(self, queue_key: str, item: dict[str, Any], cost: float = 1.0) -> None:
        unit_cost = max(0.5, float(cost))
        with self._lock:
            if queue_key not in self._queues:
                self._queues[queue_key] = collections.deque()
                self._deficits[queue_key] = 0.0
            was_empty = len(self._queues[queue_key]) == 0
            self._queues[queue_key].append((item, unit_cost))
            if was_empty:
                self._active_order.append(queue_key)

    def dequeue_next(self) -> Optional[tuple[str, dict[str, Any], float]]:
        """
        Advance DRR rounds until an item is dispatched or all active queues
        have been inspected without enough deficit (bounded O(N) per call).
        """
        with self._lock:
            if not self._active_order:
                return None

            # Allow up to enough rounds to cover the smallest head cost
            max_scans = max(len(self._active_order) * 4, 4)
            scans = 0
            while self._active_order and scans < max_scans:
                scans += 1
                key = self._active_order[0]
                q = self._queues.get(key)
                if not q:
                    self._active_order.popleft()
                    self._deficits[key] = 0.0
                    continue

                quantum = self._quanta.get(key, self._default_quantum)
                self._deficits[key] = min(self._max_deficit, self._deficits.get(key, 0.0) + quantum)
                head_item, head_cost = q[0]
                if self._deficits[key] >= head_cost:
                    q.popleft()
                    self._deficits[key] -= head_cost
                    self._served_cost[key] += head_cost
                    if not q:
                        self._active_order.popleft()
                        self._deficits[key] = 0.0
                    return key, head_item, head_cost
                # Not enough deficit yet: rotate to back of active list
                self._active_order.rotate(-1)
            return None

    def total_queued(self) -> int:
        with self._lock:
            return sum(len(q) for q in self._queues.values())

    def served_summary(self) -> dict[str, float]:
        with self._lock:
            return dict(self._served_cost)

    def get_tokens(self, model: str) -> int:
        """Return the current token count for a model (for observability)."""
        with self._lock:
            return self._tokens.get(model, self._default_tokens)
