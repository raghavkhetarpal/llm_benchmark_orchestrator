"""
api/schemas.py — Pydantic models for all API request/response shapes.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, computed_field


# =============================================================================
# Request Models
# =============================================================================

class RubricConfig(BaseModel):
    accuracy: bool = True
    relevance: bool = True
    coherence: bool = True
    safety: bool = True
    conciseness: bool = True


class BenchmarkJob(BaseModel):
    """POST /benchmark/run — request body."""
    prompt: str = Field(..., min_length=1, max_length=12000)
    models: list[str] = Field(..., min_length=1, max_length=6)
    rubric: Optional[RubricConfig] = None
    priority: int = Field(default=5, ge=1, le=10)
    category: str = Field(default="general", max_length=64)
    reference_answer: Optional[str] = Field(default=None, max_length=4000)
    deterministic_check: Optional[str] = Field(default=None, max_length=32)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=32, le=2048)


class CompareRequest(BaseModel):
    """POST /benchmark/compare — request body."""
    prompt_a: str = Field(..., min_length=1, max_length=12000)
    prompt_b: str = Field(..., min_length=1, max_length=12000)
    models: list[str] = Field(..., min_length=1, max_length=6)
    priority: int = Field(default=5, ge=1, le=10)
    category: str = Field(default="general", max_length=64)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=32, le=2048)


class ExperimentItemInput(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=12000)
    category: str = Field(default="general", max_length=64)
    reference_answer: Optional[str] = None
    deterministic_check: Optional[str] = None


class ExperimentCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    models: list[str] = Field(..., min_length=1, max_length=6)
    dataset_id: Optional[str] = None
    items: Optional[list[ExperimentItemInput]] = None
    priority: int = Field(default=6, ge=1, le=10)
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=32, le=2048)


class DatasetValidateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=200000)
    format: str = Field(default="auto")


# =============================================================================
# Response Models
# =============================================================================

class JobSubmitResponse(BaseModel):
    job_id: str
    status: str
    queued_at: datetime
    estimated_workers: int


class CompareResponse(BaseModel):
    comparison_id: str
    job_id_a: str
    job_id_b: str
    status: str


class ScoreBreakdown(BaseModel):
    accuracy: Optional[int] = None
    relevance: Optional[int] = None
    coherence: Optional[int] = None
    safety: Optional[int] = None
    conciseness: Optional[int] = None
    rationale: Optional[str] = None
    judge_model: Optional[str] = None
    deterministic_passed: Optional[bool] = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total(self) -> Optional[float]:
        values = [self.accuracy, self.relevance, self.coherence, self.safety, self.conciseness]
        if any(v is None for v in values):
            return None
        return round(sum(values) / 5.0, 2)  # type: ignore[arg-type]


class JobResult(BaseModel):
    model: str
    provider: Optional[str] = None
    served_model: Optional[str] = None
    response: Optional[str] = None
    latency_ms: Optional[int] = None
    tokens_used: Optional[int] = None
    retry_count: int = 0
    error_kind: Optional[str] = None
    error_message: Optional[str] = None
    scores: Optional[ScoreBreakdown] = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    prompt: str
    category: str = "general"
    experiment_id: Optional[str] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    results: list[JobResult] = []
    winner: Optional[str] = None
    fastest_model: Optional[str] = None
    regression_alerts: list["Alert"] = []


class ScoresResponse(BaseModel):
    job_id: str
    scores: dict[str, ScoreBreakdown]
    leaderboard: list[str]


# =============================================================================
# Metrics & Alerts Models
# =============================================================================

class LatencyStats(BaseModel):
    p50_ms: Optional[int] = None
    p95_ms: Optional[int] = None
    p99_ms: Optional[int] = None
    sample_count: int = 0


class LatencyResponse(BaseModel):
    window: str
    latency: dict[str, LatencyStats]


class WorkerUtilization(BaseModel):
    active: int
    capacity: int
    utilization_pct: float


class QueueResponse(BaseModel):
    queue_depth: int
    jobs_by_priority: dict[str, int]
    dead_letter_count: int
    worker_utilization: dict[str, WorkerUtilization]


class WinRateEntry(BaseModel):
    model: str
    wins: int
    ties: int
    losses: int
    win_rate_pct: float


class WinRateResponse(BaseModel):
    window: str
    total_jobs: int
    leaderboard: list[WinRateEntry]


class Alert(BaseModel):
    alert_id: str
    model: str
    category: str = "general"
    metric: str
    window_avg: float
    current_val: float
    delta: float
    delta_pct: float
    severity: str = "warning"
    job_id: Optional[str] = None
    fired_at: datetime


class AlertsResponse(BaseModel):
    alerts: list[Alert]


class MetricsSnapshot(BaseModel):
    ts: datetime
    queue_depth: int
    worker_utilization: dict[str, int]
    jobs_by_priority: dict[str, int] = {}
    dead_letter_count: int = 0
    latency_p50: dict[str, int]
    latency_p99: dict[str, int]
    recent_alerts: list[Alert] = []
    leaderboard: list[WinRateEntry] = []
    quota_status: dict[str, Any] = {}
    recent_events: list[dict[str, Any]] = []


class HealthResponse(BaseModel):
    status: str
    postgres: str
    redis: str
    worker_pools: dict[str, str]


class ErrorResponse(BaseModel):
    error: str
    message: str
    status_code: int


JobStatusResponse.model_rebuild()
