"""
evaluator/regression.py — Statistical regression detection.

Uses a sliding window to detect drops in overall LLM judge scores compared
to recent historical performance, avoiding false positives from small
sample sizes by requiring a minimum window.
"""

import collections
from typing import Any, Dict, List, Optional


class RegressionDetector:
    """
    Detects significant drops in model performance using a rolling window.

    Maintains a deque of recent scores per model. If a new score drops
    below the window average by more than `threshold` (percentage), it
    returns an alert dictionary.
    """

    def __init__(self, window: int = 10, threshold: float = 0.10) -> None:
        """
        Initialize the detector.

        Args:
            window: Maximum number of recent scores to keep per model.
            threshold: Minimum relative drop (e.g. 0.10 for 10%) to trigger an alert.
        """
        self.window = window
        self.threshold = threshold
        # Dictionary mapping model_id -> deque of recent valid total scores
        self._scores: Dict[str, collections.deque] = {}

    def update(self, model: str, score: Optional[float]) -> None:
        """
        Add a new score to the model's sliding window history.

        Args:
            model: The model identifier.
            score: The total score (float). Does nothing if None.
        """
        if score is None:
            return

        if model not in self._scores:
            self._scores[model] = collections.deque(maxlen=self.window)
            
        self._scores[model].append(score)

    def check(self, model: str, current_score: Optional[float]) -> Optional[Dict[str, Any]]:
        """
        Check if the current score represents a regression against history.

        Requires at least 3 historical data points in the window to evaluate.
        If the drop from window average is greater than threshold, returns an alert.

        Args:
            model: The model identifier.
            current_score: The new score to check.

        Returns:
            Alert dictionary if regression detected, else None.
        """
        if current_score is None:
            return None

        if model not in self._scores:
            return None

        history = self._scores[model]
        
        # Minimum window size to prevent false positives from outlier first queries
        if len(history) < 3:
            return None

        window_avg = sum(history) / len(history)

        # Calculate the drop relative to the average
        # E.g. avg = 9.0, current = 7.0 -> delta = 2.0 -> (2.0 / 9.0) = ~22%
        delta = window_avg - current_score

        # Only alert if the current score is WORSE (delta > 0) and exceeds threshold
        if delta > 0 and (delta / window_avg) > self.threshold:
            delta_pct = round((delta / window_avg) * 100, 2)
            return {
                "model": model,
                "metric": "total_score",
                "window_avg": window_avg,
                "current_val": current_score,
                "delta": delta,
                "delta_pct": delta_pct,
            }

        return None

    def get_window(self, model: str) -> List[float]:
        """
        Get the current historical window of scores for a model.

        Args:
            model: The model identifier.

        Returns:
            List of floats representing recent scores, or empty list if no history.
        """
        if model in self._scores:
            return list(self._scores[model])
        return []
