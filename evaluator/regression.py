"""
evaluator/regression.py — Sliding-window regression detector.

Reads REGRESSION_WINDOW and REGRESSION_THRESHOLD from environment variables
and tracks per-(model, category) windows so differences in task difficulty across
categories do not trigger false-positive quality regression alerts.
"""

from collections import deque
import os
from typing import Optional


class RegressionDetector:
    """Detects quality drops compared to a rolling baseline per (model, category)."""

    def __init__(
        self,
        window: Optional[int] = None,
        threshold: Optional[float] = None,
    ) -> None:
        self.window = window if window is not None else int(os.getenv("REGRESSION_WINDOW", "10"))
        self.threshold = (
            threshold if threshold is not None else float(os.getenv("REGRESSION_THRESHOLD", "0.10"))
        )
        self._windows: dict[tuple[str, str], deque[float]] = {}

    def _key(self, model: str, category: str = "general") -> tuple[str, str]:
        return (model, category or "general")

    def update(self, model: str, score: Optional[float], category: str = "general") -> None:
        if score is None:
            return
        k = self._key(model, category)
        if k not in self._windows:
            self._windows[k] = deque(maxlen=self.window)
        self._windows[k].append(float(score))

    def check(
        self,
        model: str,
        current_score: Optional[float],
        category: str = "general",
    ) -> Optional[dict]:
        if current_score is None:
            return None

        k = self._key(model, category)
        history = self._windows.get(k)
        if not history or len(history) < 3:
            return None

        window_avg = sum(history) / len(history)
        if window_avg <= 0:
            return None

        drop = window_avg - float(current_score)
        drop_pct = drop / window_avg

        if drop_pct > self.threshold:
            severity = "critical" if drop_pct >= (self.threshold * 2.5) else "warning"
            return {
                "model": model,
                "category": category or "general",
                "metric": "total_score",
                "window_avg": round(window_avg, 4),
                "current_val": round(float(current_score), 4),
                "delta": round(drop, 4),
                "delta_pct": round(drop_pct * 100, 2),
                "severity": severity,
            }

        return None

    def get_window(self, model: str, category: str = "general") -> list[float]:
        k = self._key(model, category)
        if k not in self._windows:
            return []
        return list(self._windows[k])
