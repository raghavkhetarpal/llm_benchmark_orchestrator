export interface ModelSpec {
  model_id: string;
  provider: string;
  provider_display_name: string;
  display_name: string;
  family: string;
  availability: "active" | "transient_degraded" | "disabled";
  free_tier: boolean;
  requires_billing: boolean;
  enabled_by_default: boolean;
  enabled: boolean;
  credentials_configured: boolean;
  selectable: boolean;
  capabilities: string[];
  context_window: number;
  default_max_tokens: number;
  concurrency: number;
  rpm_limit: number;
  tpm_limit?: number | null;
  rpd_limit?: number | null;
  is_judge_capable: boolean;
  is_reasoning_model: boolean;
  description: string;
}

export interface ProviderSpec {
  provider: string;
  display_name: string;
  credential_env_var: string;
  free_tier: boolean;
  requires_billing: boolean;
  enabled_by_default: boolean;
  enabled: boolean;
  credentials_configured: boolean;
  docs_url: string;
  default_concurrency: number;
  rpm_limit: number;
  tpm_limit?: number | null;
  rpd_limit?: number | null;
  notes: string;
}

export interface ScoreBreakdown {
  accuracy: number | null;
  relevance: number | null;
  coherence: number | null;
  safety: number | null;
  conciseness: number | null;
  total: number | null;
  rationale?: string | null;
  judge_model?: string | null;
  deterministic_passed?: boolean | null;
}

export interface JobResult {
  model: string;
  provider?: string | null;
  served_model?: string | null;
  response: string | null;
  latency_ms: number | null;
  tokens_used: number | null;
  retry_count: number;
  error_kind?: string | null;
  error_message?: string | null;
  scores: ScoreBreakdown | null;
}

export interface JobStatusResponse {
  job_id: string;
  status: string;
  prompt: string;
  category: string;
  experiment_id?: string | null;
  created_at: string;
  completed_at: string | null;
  results: JobResult[];
  winner: string | null;
  fastest_model?: string | null;
  is_simulated?: boolean;
}

export interface OverviewStats {
  mode?: string;
  is_simulated?: boolean;
  total_jobs: number;
  done_jobs: number;
  active_jobs: number;
  total_evaluations: number;
  successful_evaluations: number;
  failed_evaluations: number;
  success_rate_pct: number;
  avg_quality_score: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  p99_latency_ms: number | null;
  activity_series: Array<{
    bucket: string;
    evaluations: number;
    successes: number;
  }>;
}

export interface LeaderboardEntry {
  model: string;
  provider?: string;
  evaluations: number;
  success_rate_pct: number;
  avg_score: number | null;
  win_rate_pct: number;
  tie_rate_pct: number;
  comparisons: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  p99_latency_ms: number | null;
  avg_tokens: number | null;
}

export interface ExperimentRecord {
  experiment_id: string;
  name: string;
  description: string;
  dataset_name: string;
  category: string;
  models: string[];
  status: string;
  total_prompts: number;
  total_evaluations: number;
  jobs_created?: number;
  completed_evaluations?: number;
  failed_evaluations?: number;
  avg_score?: number | null;
  created_at: string;
  completed_at?: string | null;
  is_simulated?: boolean;
}

export interface DatasetSpec {
  id: string;
  version?: string;
  name: string;
  description: string;
  category: string;
  item_count: number;
}

export interface ExperimentDetailResponse {
  experiment: ExperimentRecord;
  jobs: Array<{
    job_id: string;
    prompt: string;
    status: string;
    category?: string;
    avg_score?: number | null;
    created_at: string;
  }>;
  model_summary: Array<{
    model: string;
    evaluations: number;
    successes: number;
    avg_score: number | null;
    avg_latency_ms: number | null;
    avg_tokens: number | null;
  }>;
}

export interface AlertItem {
  alert_id: string;
  model: string;
  category: string;
  metric: string;
  window_avg: number;
  current_val: number;
  delta: number;
  delta_pct: number;
  severity: string;
  job_id?: string | null;
  fired_at: string;
}

export interface LifecycleEvent {
  ts: string;
  stage: string;
  job_id: string;
  model?: string | null;
  detail: string;
}

export interface MetricsSnapshot {
  ts: string;
  queue_depth: number;
  worker_utilization: Record<string, number>;
  jobs_by_priority: Record<string, number>;
  dead_letter_count: number;
  latency_p50: Record<string, number>;
  latency_p99: Record<string, number>;
  recent_alerts: AlertItem[];
  quota_status?: Record<
    string,
    {
      rpm_used: number;
      rpm_limit: number;
      tpm_used: number;
      tpm_limit?: number | null;
      rpd_used: number;
      rpd_limit?: number | null;
      cooldown_remaining_s: number;
      exhausted: boolean;
      status: string;
    }
  >;
  recent_events?: LifecycleEvent[];
}
