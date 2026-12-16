"""
workers/metrics.py — JobMetrics dataclass for per-job execution metrics.

Captures wall-clock latency, TTFT, token usage, retry count, and error
information for each worker execution. Includes to_dict() for serialization
by the dispatcher and DB layer without requiring Pydantic.
"""

import time
from dataclasses import dataclass, field, asdict
from typing import Optional


@dataclass
class JobMetrics:
    """
    Per-job execution metrics captured by each worker.

    Attributes:
        job_id: UUID string of the benchmark job.
        model: Model identifier (e.g. 'gpt-4o', 'llama3-70b-8192').
        latency_ms: Total wall-clock latency in milliseconds.
        ttft_ms: Time-to-first-token in milliseconds (if streaming).
        tokens_used: Total tokens consumed (prompt + completion).
        retry_count: Number of retry attempts before success.
        error: Error message string if the execution failed, else None.
    """
    job_id: str = ""
    model: str = ""
    latency_ms: Optional[int] = None
    ttft_ms: Optional[int] = None
    tokens_used: Optional[int] = None
    retry_count: int = 0
    error: Optional[str] = None
    served_model: Optional[str] = None

    def to_dict(self) -> dict:
        """
        Serialize to a plain dict for the dispatcher and DB layer.

        Returns a dict with all fields. None values are preserved
        so the DB layer can distinguish missing from zero.
        """
        return asdict(self)
