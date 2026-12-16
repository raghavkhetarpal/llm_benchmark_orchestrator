"use client";

import React, { useEffect, useState } from "react";
import {
  Check,
  Copy,
  Download,
  Play,
  RotateCcw,
  Sparkles,
  Zap,
  AlertCircle,
  Loader2,
} from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import { EvaluationCharts } from "@/components/ScoreCharts";
import type { JobResult, JobStatusResponse, ModelSpec } from "@/lib/types";

const EXAMPLE_PROMPTS = [
  {
    label: "Distributed Systems",
    category: "general_knowledge",
    prompt:
      "Explain the difference between at-least-once and at-most-once delivery in message queues, and how idempotency keys make at-least-once safe.",
  },
  {
    label: "Python Algorithm",
    category: "coding",
    prompt:
      "Write a clean Python function `merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]` with O(n log n) time complexity and edge-case handling.",
  },
  {
    label: "Math & Queueing",
    category: "mathematical_reasoning",
    prompt:
      "A queue receives 12 requests per minute and each worker takes 15 seconds per request. What is the minimum number of workers needed to keep the queue stable? Show your steps.",
  },
  {
    label: "Structured JSON",
    category: "structured_output",
    prompt:
      "Return ONLY a valid JSON object with keys `service` ('modelbench'), `status` ('healthy'), and `tiers` (array of 3 strings). No markdown.",
  },
];

export default function PlaygroundPage() {
  const { demoMode } = useAppContext();
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [selectedModels, setSelectedModels] = useState<string[]>([
    "qwen/qwen3.8-27b",
    "gemini-3.5-flash-lite",
    "openrouter/free",
  ]);
  const [prompt, setPrompt] = useState(EXAMPLE_PROMPTS[0].prompt);
  const [category, setCategory] = useState("general_knowledge");
  const [temperature, setTemperature] = useState(0.2);
  const [maxTokens, setMaxTokens] = useState(1024);
  const [priority, setPriority] = useState(1);
  const [rubric, setRubric] = useState({
    accuracy: true,
    relevance: true,
    coherence: true,
    safety: true,
    conciseness: true,
  });

  const [job, setJob] = useState<JobStatusResponse | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedModel, setCopiedModel] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ models: ModelSpec[] }>("/models")
      .then((res) => {
        setModels(res.models);
        const selectable = res.models.filter((m) => m.selectable).map((m) => m.model_id);
        setSelectedModels((prev) => {
          const valid = prev.filter((id) => selectable.includes(id));
          return valid.length > 0 ? valid : selectable.slice(0, 3);
        });
      })
      .catch(() => {});
  }, []);

  // Poll active job for progressive per-model results
  useEffect(() => {
    if (!job || demoMode) return;
    if (["done", "failed", "completed_with_errors", "cancelled"].includes(job.status)) return;

    const timer = setInterval(async () => {
      try {
        const updated = await apiFetch<JobStatusResponse>(`/benchmark/${job.job_id}`);
        setJob(updated);
      } catch {
        // ignore transient poll failure
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [job, demoMode]);

  const toggleModel = (id: string) => {
    setSelectedModels((prev) =>
      prev.includes(id)
        ? prev.filter((m) => m !== id)
        : prev.length < 6
        ? [...prev, id]
        : prev
    );
  };

  const handleRun = async () => {
    setError(null);
    if (!prompt.trim()) {
      setError("Prompt cannot be empty.");
      return;
    }
    if (selectedModels.length === 0) {
      setError("Select at least one model.");
      return;
    }

    setSubmitting(true);
    try {
      if (demoMode) {
        const demoRes = await apiFetch<{ jobs: JobStatusResponse[] }>("/demo/jobs");
        setJob(demoRes.jobs[0]);
      } else {
        const sub = await apiFetch<{ job_id: string; status: string }>("/benchmark/run", {
          method: "POST",
          body: JSON.stringify({
            prompt,
            models: selectedModels,
            priority,
            category,
            temperature,
            max_tokens: maxTokens,
            rubric,
          }),
        });
        const initial = await apiFetch<JobStatusResponse>(`/benchmark/${sub.job_id}`);
        setJob(initial);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to submit benchmark");
    } finally {
      setSubmitting(false);
    }
  };

  const copyResponse = (model: string, text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedModel(model);
    setTimeout(() => setCopiedModel(null), 1500);
  };

  const getModelState = (modelId: string): { label: string; tone: string } => {
    const res = job?.results.find((r) => r.model === modelId);
    if (!res) {
      if (!job) return { label: "Ready", tone: "text-[var(--text-muted)]" };
      if (job.status === "queued") return { label: "Queued", tone: "text-amber-400" };
      if (job.status === "running") return { label: "Running / Evaluating", tone: "text-blue-400" };
      return { label: "Pending", tone: "text-[var(--text-muted)]" };
    }
    if (res.error_kind === "rate_limit") return { label: "Rate Limited", tone: "text-amber-400" };
    if (res.error_kind === "quota_exhausted") return { label: "Quota Exhausted", tone: "text-red-400" };
    if (res.error_kind || res.response?.startsWith("[Worker Failed]"))
      return { label: "Failed", tone: "text-red-400" };
    if (!res.scores) return { label: "Evaluating", tone: "text-blue-400" };
    return { label: "Completed", tone: "text-emerald-400" };
  };

  const grouped = models.reduce<Record<string, ModelSpec[]>>((acc, m) => {
    acc[m.provider_display_name] = acc[m.provider_display_name] || [];
    acc[m.provider_display_name].push(m);
    return acc;
  }, {});

  const displayResults: JobResult[] = job
    ? job.results
    : [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">LLM Evaluation Playground</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Run a prompt concurrently across free-tier providers, compare responses side-by-side, and inspect LLM-as-a-judge scores.
          </p>
        </div>
        {job && !demoMode && (
          <div className="flex items-center gap-2">
            <button
              onClick={handleRun}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              <span>Rerun</span>
            </button>
            <a
              href={`${API_BASE}/benchmark/${job.job_id}/export?format=json`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Export JSON</span>
            </a>
          </div>
        )}
      </div>

      {/* Config + Prompt Panel */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-medium text-[var(--text-muted)]">Prompt</label>
            <div className="flex flex-wrap gap-1.5">
              {EXAMPLE_PROMPTS.map((ex) => (
                <button
                  key={ex.label}
                  onClick={() => {
                    setPrompt(ex.prompt);
                    setCategory(ex.category);
                  }}
                  className="px-2 py-1 rounded text-xs border border-[var(--border)] hover:bg-[var(--surface-elevated)] text-[var(--text-muted)] hover:text-[var(--text)]"
                >
                  {ex.label}
                </button>
              ))}
            </div>
          </div>

          <textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={5}
            placeholder="Enter a prompt to benchmark across multiple LLMs..."
            className="w-full rounded-md border border-[var(--border)] bg-[var(--bg)] p-3 text-sm focus:outline-none focus:border-[var(--accent)]"
          />

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-1">
            <div>
              <label className="block text-[11px] text-[var(--text-muted)] mb-1">Category</label>
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 text-xs"
              >
                <option value="general_knowledge">General</option>
                <option value="coding">Coding</option>
                <option value="mathematical_reasoning">Math</option>
                <option value="logical_reasoning">Logic</option>
                <option value="summarization">Summarization</option>
                <option value="structured_output">Structured JSON</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-[var(--text-muted)] mb-1">Temperature ({temperature})</label>
              <input
                type="range"
                min={0}
                max={1.5}
                step={0.1}
                value={temperature}
                onChange={(e) => setTemperature(parseFloat(e.target.value))}
                className="w-full"
              />
            </div>
            <div>
              <label className="block text-[11px] text-[var(--text-muted)] mb-1">Max Tokens</label>
              <input
                type="number"
                min={128}
                max={2048}
                step={128}
                value={maxTokens}
                onChange={(e) => setMaxTokens(parseInt(e.target.value, 10) || 1024)}
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 text-xs font-mono"
              />
            </div>
            <div>
              <label className="block text-[11px] text-[var(--text-muted)] mb-1">Priority (1=High)</label>
              <input
                type="number"
                min={1}
                max={10}
                value={priority}
                onChange={(e) => setPriority(parseInt(e.target.value, 10) || 5)}
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] px-2 py-1.5 text-xs font-mono"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-[var(--border)]">
            <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--text-muted)]">
              <span className="font-medium text-[var(--text)]">Rubric:</span>
              {(Object.keys(rubric) as Array<keyof typeof rubric>).map((dim) => (
                <label key={dim} className="inline-flex items-center gap-1 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={rubric[dim]}
                    onChange={() => setRubric({ ...rubric, [dim]: !rubric[dim] })}
                  />
                  <span className="capitalize">{dim}</span>
                </label>
              ))}
            </div>

            <button
              onClick={handleRun}
              disabled={submitting}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-50"
            >
              {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              <span>{demoMode ? "Run Demo Evaluation" : "Run Benchmark"}</span>
            </button>
          </div>
        </div>

        {/* Model Selector */}
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3 max-h-[380px] overflow-y-auto">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium">Models ({selectedModels.length}/6)</span>
            <span className="text-[11px] text-[var(--text-muted)]">Free-tier verified</span>
          </div>
          {Object.entries(grouped).map(([provName, list]) => (
            <div key={provName} className="space-y-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                {provName}
              </div>
              {list.map((m) => {
                const checked = selectedModels.includes(m.model_id);
                return (
                  <button
                    key={m.model_id}
                    type="button"
                    disabled={!m.selectable && !demoMode}
                    onClick={() => toggleModel(m.model_id)}
                    className={`w-full text-left p-2 rounded border text-xs transition-colors flex items-center justify-between gap-2 ${
                      checked
                        ? "border-[var(--accent)] bg-[var(--accent-muted)]"
                        : "border-[var(--border)] hover:bg-[var(--surface-elevated)]"
                    } ${!m.selectable && !demoMode ? "opacity-45 cursor-not-allowed" : ""}`}
                  >
                    <div className="min-w-0">
                      <div className="font-mono truncate">{m.model_id}</div>
                      <div className="text-[10px] text-[var(--text-muted)]">
                        {Math.round(m.context_window / 1024)}K ctx · {m.free_tier ? "Free" : "Paid"}
                      </div>
                    </div>
                    {checked && <Check className="h-3.5 w-3.5 text-[var(--accent)] shrink-0" />}
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-md border border-red-500/40 bg-red-500/10 text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* Live Execution Progress */}
      {job && (
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-xs">
              <span className="font-mono text-[var(--text-muted)]">Job: {job.job_id}</span>
              <span className="px-2 py-0.5 rounded font-mono border border-[var(--border)]">
                {job.status}
              </span>
              {job.is_simulated && (
                <span className="px-2 py-0.5 rounded text-[11px] bg-amber-500/15 text-amber-400 border border-amber-500/30">
                  Demo Fixture
                </span>
              )}
            </div>
            <div className="flex items-center gap-3 text-xs">
              {job.winner && job.winner !== "pending" && job.winner !== "none" && (
                <span className="inline-flex items-center gap-1 text-amber-400 font-medium">
                  <Sparkles className="h-3.5 w-3.5" />
                  Highest Judge Score: <span className="font-mono">{job.winner}</span>
                </span>
              )}
              {job.fastest_model && (
                <span className="inline-flex items-center gap-1 text-emerald-400 font-medium">
                  <Zap className="h-3.5 w-3.5" />
                  Fastest: <span className="font-mono">{job.fastest_model}</span>
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {(demoMode ? job.results.map((r) => r.model) : selectedModels).map((m) => {
              const st = getModelState(m);
              return (
                <div
                  key={m}
                  className="px-2.5 py-1 rounded border border-[var(--border)] bg-[var(--surface-elevated)] text-xs flex items-center gap-2"
                >
                  <span className="font-mono">{m}</span>
                  <span className={`font-medium ${st.tone}`}>{st.label}</span>
                </div>
              );
            })}
          </div>
          <p className="text-[11px] text-[var(--text-muted)]">
            Note: Automated LLM-as-a-judge scores are heuristic estimates, not objective ground truth.
          </p>
        </div>
      )}

      {/* Side-by-side Responses */}
      {displayResults.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {displayResults.map((res) => {
            const isFailed = Boolean(res.error_kind) || res.response?.startsWith("[Worker Failed]");
            const isWinner = job?.winner === res.model;
            const isFastest = job?.fastest_model === res.model;
            return (
              <div
                key={res.model}
                className={`p-4 rounded-lg border bg-[var(--surface)] flex flex-col gap-3 ${
                  isWinner ? "border-amber-500/50" : "border-[var(--border)]"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm font-semibold">{res.model}</span>
                      {isWinner && (
                        <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-amber-500/15 text-amber-400 border border-amber-500/30">
                          Top Score
                        </span>
                      )}
                      {isFastest && (
                        <span className="px-1.5 py-0.5 rounded text-[10px] font-medium bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                          Fastest
                        </span>
                      )}
                    </div>
                    <div className="text-xs text-[var(--text-muted)] font-mono mt-0.5">
                      {res.latency_ms != null ? `${res.latency_ms} ms` : "—"} ·{" "}
                      {res.tokens_used != null ? `${res.tokens_used} tokens` : "—"} · retries: {res.retry_count}
                      {res.served_model && res.served_model !== res.model && (
                        <span className="ml-2 px-1.5 py-0.5 rounded bg-[var(--surface-elevated)] border border-[var(--border)]">
                          routed → {res.served_model}
                        </span>
                      )}
                    </div>
                  </div>
                  {res.response && !isFailed && (
                    <button
                      onClick={() => copyResponse(res.model, res.response || "")}
                      className="p-1.5 rounded border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
                      aria-label="Copy response"
                    >
                      {copiedModel === res.model ? (
                        <Check className="h-3.5 w-3.5 text-emerald-400" />
                      ) : (
                        <Copy className="h-3.5 w-3.5 text-[var(--text-muted)]" />
                      )}
                    </button>
                  )}
                </div>

                {isFailed ? (
                  <div className="p-3 rounded border border-red-500/30 bg-red-500/10 text-red-400 text-xs flex items-start gap-2">
                    <AlertCircle className="h-4 w-4 shrink-0 mt-0.5" />
                    <div>
                      <div className="font-semibold">{res.error_kind || "worker_error"}</div>
                      <div>{res.error_message || res.response}</div>
                    </div>
                  </div>
                ) : (
                  <pre className="p-3 rounded bg-[var(--bg)] border border-[var(--border)] text-xs whitespace-pre-wrap font-sans max-h-64 overflow-y-auto leading-relaxed">
                    {res.response || "(Empty response)"}
                  </pre>
                )}

                {res.scores && res.scores.total !== null && (
                  <div className="pt-2 border-t border-[var(--border)] space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-[var(--text-muted)]">
                        Judge ({res.scores.judge_model || "auto"}):
                      </span>
                      <span className="font-mono font-semibold text-sm">
                        {res.scores.total} / 10
                      </span>
                    </div>
                    <div className="grid grid-cols-5 gap-1.5 text-center font-mono text-[11px]">
                      {(["accuracy", "relevance", "coherence", "safety", "conciseness"] as const).map(
                        (k) => (
                          <div
                            key={k}
                            className="p-1.5 rounded bg-[var(--surface-elevated)] border border-[var(--border)]"
                          >
                            <div className="text-[10px] text-[var(--text-muted)] capitalize">
                              {k === "conciseness" ? "Concise" : k}
                            </div>
                            <div className="font-semibold">{res.scores?.[k] ?? "—"}</div>
                          </div>
                        )
                      )}
                    </div>
                    {res.scores.rationale && (
                      <p className="text-xs text-[var(--text-muted)] italic">
                        “{res.scores.rationale}”
                      </p>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      {/* Charts */}
      {displayResults.length > 0 && <EvaluationCharts results={displayResults} />}
    </div>
  );
}
