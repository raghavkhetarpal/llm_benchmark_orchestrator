import {
  DEMO_ALERTS,
  DEMO_DATASETS,
  DEMO_EVENTS,
  DEMO_EXPERIMENTS,
  DEMO_EXPERIMENT_DETAIL,
  DEMO_JOBS,
  DEMO_LEADERBOARD,
  DEMO_MODELS,
  DEMO_OVERVIEW,
  DEMO_PROVIDERS,
} from "./demo-data";

export const IS_DEMO_ONLY = process.env.NEXT_PUBLIC_DEMO_ONLY === "true";

export const API_BASE = IS_DEMO_ONLY
  ? "demo://static-fixtures"
  : process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface ApiResponseMeta {
  status: number;
  latencyMs: number;
  rawText: string;
}

export class ApiError extends Error {
  status: number;
  latencyMs: number;
  rawBody: string;

  constructor(message: string, status: number, latencyMs: number, rawBody: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.latencyMs = latencyMs;
    this.rawBody = rawBody;
  }
}

function handleDemoRequest<T>(path: string, options?: RequestInit): { data: T; meta: ApiResponseMeta } {
  const cleanPath = path.split("?")[0];
  const qs = path.includes("?") ? new URLSearchParams(path.split("?")[1]) : new URLSearchParams();
  let payload: unknown = null;
  let status = 200;

  if (cleanPath === "/health") {
    payload = {
      status: "demo",
      postgres: "recorded_fixture",
      redis: "recorded_fixture",
      worker_pools: Object.fromEntries(DEMO_MODELS.map((m) => [m.model_id, "recorded_demo"])),
    };
  } else if (cleanPath === "/models") {
    payload = {
      models: DEMO_MODELS,
      judge_chain: ["openai/gpt-oss-120b"],
    };
  } else if (cleanPath === "/providers") {
    payload = { providers: DEMO_PROVIDERS };
  } else if (cleanPath === "/datasets") {
    payload = { datasets: DEMO_DATASETS };
  } else if (cleanPath === "/metrics/overview") {
    payload = DEMO_OVERVIEW;
  } else if (cleanPath === "/metrics/leaderboard") {
    payload = {
      window: qs.get("window") || "7d",
      category: qs.get("category") || null,
      leaderboard: DEMO_LEADERBOARD,
    };
  } else if (cleanPath === "/metrics/queue") {
    payload = {
      queue_depth: 0,
      jobs_by_priority: { "high(1-3)": 0, "normal(4-7)": 0, "low(8-10)": 0 },
      dead_letter_count: 2,
      worker_utilization: {
        "qwen/qwen3.8-27b": { active: 0, capacity: 4, utilization_pct: 0 },
        "gemini-3.5-flash-lite": { active: 0, capacity: 3, utilization_pct: 0 },
        "google/gemma-4-26b-a4b-it:free": { active: 0, capacity: 2, utilization_pct: 0 },
      },
    };
  } else if (cleanPath === "/metrics/quota") {
    payload = {
      providers: {
        groq: { rpm_used: 0, rpm_limit: 30, tpm_used: 0, tpm_limit: 8000, rpd_used: 10, rpd_limit: 1000, cooldown_remaining_s: 0, status: "demo_fixture" },
        gemini: { rpm_used: 0, rpm_limit: 15, tpm_used: 0, tpm_limit: 250000, rpd_used: 5, rpd_limit: 1000, cooldown_remaining_s: 0, status: "demo_fixture" },
        openrouter: { rpm_used: 0, rpm_limit: 20, tpm_used: 0, tpm_limit: null, rpd_used: 5, rpd_limit: 50, cooldown_remaining_s: 0, status: "demo_rate_limited_2_of_5" },
      },
    };
  } else if (cleanPath === "/metrics/events") {
    const lim = Number(qs.get("limit") || "20");
    payload = { events: DEMO_EVENTS.slice(0, lim) };
  } else if (cleanPath === "/alerts") {
    const model = qs.get("model");
    const filtered = model ? DEMO_ALERTS.filter((a) => a.model.includes(model)) : DEMO_ALERTS;
    payload = { alerts: filtered };
  } else if (cleanPath === "/benchmark/history") {
    const search = (qs.get("search") || "").toLowerCase();
    const st = qs.get("status") || "";
    const filtered = DEMO_JOBS.filter((j) => {
      if (search && !j.prompt.toLowerCase().includes(search)) return false;
      if (st && j.status !== st) return false;
      return true;
    }).map((j) => ({
      job_id: j.job_id,
      prompt: j.prompt,
      models: j.results.map((r) => r.model),
      status: j.status,
      category: j.category,
      avg_score: 9.7,
      created_at: j.created_at,
    }));
    payload = { total: filtered.length, limit: 25, offset: 0, jobs: filtered };
  } else if (cleanPath === "/benchmark/run" && options?.method === "POST") {
    status = 202;
    const body = options.body ? JSON.parse(String(options.body)) : {};
    const matched =
      DEMO_JOBS.find((j) => j.category === body.category) || DEMO_JOBS[0];
    payload = {
      job_id: matched.job_id,
      status: "queued",
      queued_at: new Date().toISOString(),
      estimated_workers: (body.models || []).length || 3,
    };
  } else if (cleanPath === "/benchmark/compare" && options?.method === "POST") {
    status = 202;
    payload = {
      comparison_id: "cmp-demo-01",
      job_id_a: DEMO_JOBS[0].job_id,
      job_id_b: DEMO_JOBS[1].job_id,
      status: "queued",
    };
  } else if (cleanPath.startsWith("/benchmark/")) {
    const jobId = cleanPath.replace("/benchmark/", "");
    const found = DEMO_JOBS.find((j) => j.job_id === jobId) || DEMO_JOBS[0];
    payload = found;
  } else if (cleanPath === "/experiments") {
    if (options?.method === "POST") {
      status = 202;
      payload = {
        experiment_id: DEMO_EXPERIMENTS[0].experiment_id,
        name: DEMO_EXPERIMENTS[0].name,
        status: "completed_with_errors",
      };
    } else {
      payload = { experiments: DEMO_EXPERIMENTS };
    }
  } else if (cleanPath.startsWith("/experiments/")) {
    payload = DEMO_EXPERIMENT_DETAIL;
  } else {
    throw new ApiError(`Unsupported demo route: ${cleanPath}`, 404, 1, JSON.stringify({ detail: "Not found in demo fixtures" }));
  }

  const rawText = JSON.stringify(payload);
  return {
    data: payload as T,
    meta: { status, latencyMs: 1, rawText },
  };
}

export async function apiRequest<T>(
  path: string,
  options?: RequestInit
): Promise<{ data: T; meta: ApiResponseMeta }> {
  if (IS_DEMO_ONLY) {
    return handleDemoRequest<T>(path, options);
  }

  const start = performance.now();
  const baseHeaders: Record<string, string> = {};
  if (options?.body) {
    baseHeaders["Content-Type"] = "application/json";
  }

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers: {
        ...baseHeaders,
        ...(options?.headers || {}),
      },
      cache: "no-store",
    });
  } catch (err) {
    const latencyMs = Math.round(performance.now() - start);
    const msg = err instanceof Error ? err.message : "Network request failed";
    throw new ApiError(msg, 0, latencyMs, msg);
  }

  const latencyMs = Math.round(performance.now() - start);
  const rawText = await res.text();

  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const parsed = JSON.parse(rawText);
      message = parsed.message || parsed.detail || message;
    } catch {
      // keep rawText in rawBody
    }
    throw new ApiError(message, res.status, latencyMs, rawText);
  }

  const data = (rawText ? JSON.parse(rawText) : null) as T;
  return {
    data,
    meta: {
      status: res.status,
      latencyMs,
      rawText,
    },
  };
}
