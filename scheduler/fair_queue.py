"""
scheduler/fair_queue.py — WeightedFairQueue: token bucket per model.

Prevents any single model from monopolizing workers when multiple models
share the queue. The dispatcher calls can_dispatch() before routing a job,
and consume() after dispatching. refill() is called on a time interval by
the dispatcher — there is no auto-refill inside can_dispatch().
"""

import threading
from typing import Optional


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
        """Return the current token count for a model (for observability)."""
        with self._lock:
            return self._tokens.get(model, self._default_tokens)
