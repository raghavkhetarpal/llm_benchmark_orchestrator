"""
api/schemas.py — Pydantic models for all API request/response shapes.

Every field name and type matches the JSON shapes in API_SPEC.md exactly.
ScoreBreakdown.total is a computed_field (not stored) — the DB handles
storage via a GENERATED ALWAYS AS column.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field, computed_field


# =============================================================================
# Request Models
# =============================================================================

class RubricConfig(BaseModel):
    """Which scoring dimensions to evaluate. Defaults to all five enabled."""
    accuracy: bool = True
    relevance: bool = True
    coherence: bool = True
    safety: bool = True
    conciseness: bool = True


class BenchmarkJob(BaseModel):
    """POST /benchmark/run — request body."""
    prompt: str
    models: list[str]
    rubric: Optional[RubricConfig] = None
    priority: int = Field(default=5, ge=1, le=10)


class CompareRequest(BaseModel):
    """POST /benchmark/compare — request body."""
    prompt_a: str
    prompt_b: str
    models: list[str]
    priority: int = Field(default=5, ge=1, le=10)


# =============================================================================
# Response Models
# =============================================================================

class JobSubmitResponse(BaseModel):
    """POST /benchmark/run — 202 Accepted response."""
    job_id: str
    status: str
    queued_at: datetime
    estimated_workers: int


class CompareResponse(BaseModel):
    """POST /benchmark/compare — 202 Accepted response."""
    comparison_id: str
    job_id_a: str
    job_id_b: str
    status: str


class ScoreBreakdown(BaseModel):
    """
    Scoring breakdown for a single model result.

    total is a computed_field: (accuracy + relevance + coherence + safety + conciseness) / 5.0
    Storage is handled by the DB's GENERATED ALWAYS AS column.
    """
    accuracy: Optional[int] = None
    relevance: Optional[int] = None
    coherence: Optional[int] = None
    safety: Optional[int] = None
    conciseness: Optional[int] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> Optional[float]:
        values = [self.accuracy, self.relevance, self.coherence, self.safety, self.conciseness]
        if any(v is None for v in values):
            return None
        return round(sum(values) / 5.0, 1)


class JobResult(BaseModel):
    """Single model result within a job status response."""
    model: str
    response: Optional[str] = None
    latency_ms: Optional[int] = None
    tokens_used: Optional[int] = None
    retry_count: int = 0
    scores: Optional[ScoreBreakdown] = None


class JobStatusResponse(BaseModel):
    """GET /benchmark/{job_id} — full response with results and alerts."""
    job_id: str
    status: str
    prompt: str
    created_at: datetime
    completed_at: Optional[datetime] = None
    results: list[JobResult] = []
    winner: Optional[str] = None
    regression_alerts: list["Alert"] = []


class ScoresResponse(BaseModel):
    """GET /benchmark/{job_id}/scores — scores-only response."""
    job_id: str
    scores: dict[str, ScoreBreakdown]
    leaderboard: list[str]


# =============================================================================
# Metrics Models
# =============================================================================

class LatencyStats(BaseModel):
    """Per-model latency stats."""
    p50_ms: Optional[int] = None
    p99_ms: Optional[int] = None
    sample_count: int = 0


class LatencyResponse(BaseModel):
    """GET /metrics/latency — response."""
    window: str
    latency: dict[str, LatencyStats]


class WorkerUtilization(BaseModel):
    """Per-model worker utilization stats."""
    active: int
    capacity: int
    utilization_pct: float


class QueueResponse(BaseModel):
    """GET /metrics/queue — response."""
    queue_depth: int
    jobs_by_priority: dict[str, int]
    dead_letter_count: int
    worker_utilization: dict[str, WorkerUtilization]


class WinRateEntry(BaseModel):
    """Single model entry in the win-rate leaderboard."""
    model: str
    wins: int
    ties: int
    losses: int
    win_rate_pct: float


class WinRateResponse(BaseModel):
    """GET /metrics/win-rate — response."""
    window: str
    total_jobs: int
    leaderboard: list[WinRateEntry]


# =============================================================================
# Alerts
# =============================================================================

class Alert(BaseModel):
    """Regression alert — used in GET /alerts and in JobStatusResponse."""
    alert_id: str
    model: str
    metric: str
    window_avg: float
    current_val: float
    delta: float
    delta_pct: float
    fired_at: datetime


class AlertsResponse(BaseModel):
    """GET /alerts — response wrapper."""
    alerts: list[Alert]


# =============================================================================
# WebSocket
# =============================================================================

class MetricsSnapshot(BaseModel):
    """WS /ws/metrics — server → client push message (every 2s)."""
    ts: datetime
    queue_depth: int
    worker_utilization: dict[str, int]
    jobs_by_priority: dict[str, int] = {}
    dead_letter_count: int = 0
    latency_p50: dict[str, int]
    latency_p99: dict[str, int]
    recent_alerts: list[Alert] = []
    leaderboard: list[WinRateEntry] = []


# =============================================================================
# Health
# =============================================================================

class HealthResponse(BaseModel):
    """GET /health — response."""
    status: str
    postgres: str
    redis: str
    worker_pools: dict[str, str]


# =============================================================================
# Error
# =============================================================================

class ErrorResponse(BaseModel):
    """Standard error envelope."""
    error: str
    message: str
    status_code: int


# Resolve forward references
JobStatusResponse.model_rebuild()
