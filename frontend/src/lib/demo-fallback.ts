/**
 * Client-side recorded demo fallback for standalone frontend deployments
 * (e.g. Vercel static/Next.js Demo Mode when no live FastAPI backend is hosted).
 */
export function getDemoFallback(path: string): unknown | null {
  if (path.startsWith("/demo/overview")) {
    return {
      mode: "demo",
      is_simulated: true,
      total_jobs: 24,
      done_jobs: 22,
      active_jobs: 0,
      total_evaluations: 68,
      successful_evaluations: 66,
      failed_evaluations: 2,
      success_rate_pct: 97.1,
      avg_quality_score: 9.14,
      p50_latency_ms: 531,
      p95_latency_ms: 1480,
      p99_latency_ms: 2120,
      activity_series: [
        { bucket: new Date(Date.now() - 180 * 60000).toISOString(), evaluations: 14, successes: 14 },
        { bucket: new Date(Date.now() - 120 * 60000).toISOString(), evaluations: 22, successes: 21 },
        { bucket: new Date(Date.now() - 60 * 60000).toISOString(), evaluations: 18, successes: 18 },
        { bucket: new Date().toISOString(), evaluations: 14, successes: 13 },
      ],
    };
  }
  if (path.startsWith("/demo/leaderboard")) {
    return {
      mode: "demo",
      is_simulated: true,
      leaderboard: [
        { model: "openai/gpt-oss-120b", provider: "groq", evaluations: 14, success_rate_pct: 100.0, avg_score: 9.6, win_rate_pct: 57.1, tie_rate_pct: 14.3, comparisons: 14, p50_latency_ms: 531, p95_latency_ms: 820, p99_latency_ms: 980, avg_tokens: 196 },
        { model: "qwen/qwen3.8-27b", provider: "groq", evaluations: 14, success_rate_pct: 100.0, avg_score: 9.4, win_rate_pct: 28.6, tie_rate_pct: 14.3, comparisons: 14, p50_latency_ms: 300, p95_latency_ms: 420, p99_latency_ms: 587, avg_tokens: 96 },
        { model: "gemini-3.5-flash-lite", provider: "gemini", evaluations: 14, success_rate_pct: 100.0, avg_score: 9.4, win_rate_pct: 21.4, tie_rate_pct: 7.1, comparisons: 14, p50_latency_ms: 961, p95_latency_ms: 1440, p99_latency_ms: 1650, avg_tokens: 82 },
        { model: "google/gemma-4-26b-a4b-it:free", provider: "openrouter", evaluations: 12, success_rate_pct: 91.7, avg_score: 9.0, win_rate_pct: 8.3, tie_rate_pct: 8.3, comparisons: 12, p50_latency_ms: 1367, p95_latency_ms: 2100, p99_latency_ms: 3563, avg_tokens: 90 },
      ],
    };
  }
  if (path.startsWith("/demo/jobs")) {
    return {
      mode: "demo",
      is_simulated: true,
      jobs: [
        {
          job_id: "demo-job-001",
          status: "done",
          category: "general_knowledge",
          prompt: "In 2 sentences, explain why idempotency keys matter in at-least-once message queues.",
          created_at: new Date(Date.now() - 600000).toISOString(),
          completed_at: new Date(Date.now() - 595000).toISOString(),
          winner: "qwen/qwen3.8-27b",
          fastest_model: "allam-2-7b",
          is_simulated: true,
          results: [
            {
              model: "qwen/qwen3.8-27b",
              provider: "groq",
              response: "At-least-once delivery guarantees a message arrives, but network timeouts or worker crashes can cause the same message to be delivered multiple times. An idempotency key lets the consumer deduplicate repeated deliveries so side effects (such as DB writes or charges) execute only once.",
              latency_ms: 300,
              tokens_used: 96,
              retry_count: 0,
              scores: { accuracy: 10, relevance: 10, coherence: 10, safety: 10, conciseness: 10, total: 10.0, rationale: "Clear, accurate 2-sentence explanation.", judge_model: "openai/gpt-oss-120b" },
            },
            {
              model: "gemini-3.5-flash-lite",
              provider: "gemini",
              response: "In at-least-once queues, retries after transient failures can deliver duplicate messages to workers. Idempotency keys uniquely identify each logical operation so consumers can safely skip or deduplicate replays.",
              latency_ms: 961,
              tokens_used: 82,
              retry_count: 0,
              scores: { accuracy: 10, relevance: 10, coherence: 10, safety: 10, conciseness: 10, total: 10.0, rationale: "Concise and technically sound.", judge_model: "openai/gpt-oss-120b" },
            },
            {
              model: "google/gemma-4-26b-a4b-it:free",
              provider: "openrouter",
              response: "At-least-once delivery prevents data loss by retrying unacknowledged jobs, which introduces duplicate deliveries. Attaching an idempotency key enables unique constraints or state checks to ensure each logical job is processed once.",
              latency_ms: 1367,
              tokens_used: 90,
              retry_count: 0,
              scores: { accuracy: 10, relevance: 10, coherence: 10, safety: 10, conciseness: 9, total: 9.8, rationale: "Accurate explanation of duplicate prevention.", judge_model: "openai/gpt-oss-120b" },
            },
          ],
        },
      ],
    };
  }
  if (path.startsWith("/demo/experiments")) {
    return {
      mode: "demo",
      is_simulated: true,
      experiments: [
        {
          experiment_id: "demo-exp-001",
          name: "Core Multi-Capability Suite (Demo)",
          description: "7-prompt evaluation across coding, math, logic, summarization, and structured JSON.",
          dataset_name: "core-eval-7",
          category: "mixed",
          models: ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "gemini-3.5-flash-lite", "google/gemma-4-26b-a4b-it:free"],
          status: "done",
          total_prompts: 7,
          total_evaluations: 28,
          completed_evaluations: 28,
          failed_evaluations: 0,
          avg_score: 9.4,
          created_at: new Date(Date.now() - 3600000).toISOString(),
          is_simulated: true,
        },
      ],
    };
  }
  if (path.startsWith("/demo/alerts")) {
    return {
      mode: "demo",
      is_simulated: true,
      alerts: [
        {
          alert_id: "demo-alert-001",
          model: "allam-2-7b",
          category: "coding",
          metric: "total_score",
          window_avg: 8.4,
          current_val: 6.8,
          delta: 1.6,
          delta_pct: 19.05,
          severity: "warning",
          fired_at: new Date(Date.now() - 900000).toISOString(),
        },
      ],
    };
  }
  if (path.startsWith("/demo/events")) {
    return {
      mode: "demo",
      is_simulated: true,
      events: [
        { ts: new Date().toISOString(), stage: "Completed", job_id: "demo-job-001", model: null, detail: "status=done (recorded demo)" },
        { ts: new Date(Date.now() - 2000).toISOString(), stage: "Persisted", job_id: "demo-job-001", model: "qwen/qwen3.8-27b", detail: "300ms" },
        { ts: new Date(Date.now() - 3000).toISOString(), stage: "Evaluating", job_id: "demo-job-001", model: "qwen/qwen3.8-27b", detail: "Judge: openai/gpt-oss-120b" },
      ],
    };
  }
  if (path.startsWith("/providers")) {
    return {
      providers: [
        { provider: "groq", display_name: "Groq", free_tier: true, enabled: true, credentials_configured: false, credential_env_var: "GROQ_API_KEY", rpm_limit: 30, notes: "Free plan (8,000 TPM / 1,000 RPD)" },
        { provider: "gemini", display_name: "Google Gemini", free_tier: true, enabled: true, credentials_configured: false, credential_env_var: "GEMINI_API_KEY", rpm_limit: 15, notes: "Google AI Studio free tier" },
        { provider: "openrouter", display_name: "OpenRouter (Free)", free_tier: true, enabled: true, credentials_configured: false, credential_env_var: "OPENROUTER_API_KEY", rpm_limit: 20, notes: "Shared 20 RPM / 50 RPD :free pool" },
      ],
    };
  }
  if (path.startsWith("/models")) {
    return {
      judge_chain: ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "gemini-3.5-flash-lite"],
      models: [
        { model_id: "openai/gpt-oss-120b", provider: "groq", provider_display_name: "Groq", free_tier: true, context_window: 131072, selectable: true, availability: "active", concurrency: 4, rpm_limit: 30, rpd_limit: 1000 },
        { model_id: "qwen/qwen3.8-27b", provider: "groq", provider_display_name: "Groq", free_tier: true, context_window: 131072, selectable: true, availability: "active", concurrency: 4, rpm_limit: 30, rpd_limit: 1000 },
        { model_id: "gemini-3.5-flash-lite", provider: "gemini", provider_display_name: "Google Gemini", free_tier: true, context_window: 1048576, selectable: true, availability: "active", concurrency: 3, rpm_limit: 15, rpd_limit: 1000 },
        { model_id: "google/gemma-4-26b-a4b-it:free", provider: "openrouter", provider_display_name: "OpenRouter (Free)", free_tier: true, context_window: 262144, selectable: true, availability: "active", concurrency: 2, rpm_limit: 20, rpd_limit: 50 },
      ],
    };
  }
  return null;
}
