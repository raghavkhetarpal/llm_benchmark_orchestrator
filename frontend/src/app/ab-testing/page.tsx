"use client";

import React, { useEffect, useState } from "react";
import { GitCompare, Loader2, Play } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { JobStatusResponse, ModelSpec } from "@/lib/types";

export default function AbTestingPage() {
  const { demoMode } = useAppContext();
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [selectedModels, setSelectedModels] = useState<string[]>(["qwen/qwen3.8-27b", "gemini-3.5-flash-lite"]);
  const [promptA, setPromptA] = useState("Explain eventual consistency in distributed databases.");
  const [promptB, setPromptB] = useState(
    "You are a staff distributed systems engineer. Explain eventual consistency in 3 crisp bullet points with a concrete Redis/Postgres example."
  );
  const [jobA, setJobA] = useState<JobStatusResponse | null>(null);
  const [jobB, setJobB] = useState<JobStatusResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ models: ModelSpec[] }>("/models")
      .then((res) => setModels(res.models.filter((m) => m.selectable)))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!jobA || !jobB || demoMode) return;
    const terminal = (s: string) => ["done", "failed", "completed_with_errors", "cancelled"].includes(s);
    if (terminal(jobA.status) && terminal(jobB.status)) return;

    const timer = setInterval(async () => {
      try {
        const [a, b] = await Promise.all([
          apiFetch<JobStatusResponse>(`/benchmark/${jobA.job_id}`),
          apiFetch<JobStatusResponse>(`/benchmark/${jobB.job_id}`),
        ]);
        setJobA(a);
        setJobB(b);
      } catch {
        // ignore poll failure
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [jobA, jobB, demoMode]);

  const runCompare = async () => {
    setError(null);
    setRunning(true);
    try {
      if (demoMode) {
        const demoRes = await apiFetch<{ jobs: JobStatusResponse[] }>("/demo/jobs");
        setJobA(demoRes.jobs[0]);
        setJobB(demoRes.jobs[1] || demoRes.jobs[0]);
      } else {
        const cmp = await apiFetch<{ comparison_id: string; job_id_a: string; job_id_b: string }>(
          "/benchmark/compare",
          {
            method: "POST",
            body: JSON.stringify({
              prompt_a: promptA,
              prompt_b: promptB,
              models: selectedModels,
              priority: 2,
            }),
          }
        );
        const [a, b] = await Promise.all([
          apiFetch<JobStatusResponse>(`/benchmark/${cmp.job_id_a}`),
          apiFetch<JobStatusResponse>(`/benchmark/${cmp.job_id_b}`),
        ]);
        setJobA(a);
        setJobB(b);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to run comparison");
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Prompt A/B Testing</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Compare a baseline prompt against a candidate prompt across identical models. Single-prompt comparisons are directional, not statistically conclusive.
        </p>
      </div>

      {error && (
        <div className="p-3 rounded-md border border-red-500/40 bg-red-500/10 text-red-400 text-sm">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-2">
          <label className="text-xs font-medium text-[var(--text-muted)]">Prompt A (Baseline)</label>
          <textarea
            rows={4}
            value={promptA}
            onChange={(e) => setPromptA(e.target.value)}
            className="w-full rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 text-sm"
          />
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-2">
          <label className="text-xs font-medium text-[var(--text-muted)]">Prompt B (Candidate)</label>
          <textarea
            rows={4}
            value={promptB}
            onChange={(e) => setPromptB(e.target.value)}
            className="w-full rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 text-sm"
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <div className="flex flex-wrap gap-1.5">
          {models.map((m) => {
            const active = selectedModels.includes(m.model_id);
            return (
              <button
                key={m.model_id}
                onClick={() =>
                  setSelectedModels((prev) =>
                    prev.includes(m.model_id) ? prev.filter((x) => x !== m.model_id) : [...prev, m.model_id]
                  )
                }
                className={`px-2.5 py-1 rounded text-xs font-mono border ${
                  active ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--accent)]" : "border-[var(--border)]"
                }`}
              >
                {m.model_id}
              </button>
            );
          })}
        </div>
        <button
          onClick={runCompare}
          disabled={running || selectedModels.length === 0}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-50"
        >
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          <span>Compare Prompts</span>
        </button>
      </div>

      {jobA && jobB && (
        <div className="space-y-3">
          {jobA.results.map((ra) => {
            const rb = jobB.results.find((r) => r.model === ra.model);
            const scoreA = ra.scores?.total ?? null;
            const scoreB = rb?.scores?.total ?? null;
            const delta = scoreA !== null && scoreB !== null ? Number((scoreB - scoreA).toFixed(2)) : null;

            return (
              <div key={ra.model} className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <GitCompare className="h-4 w-4 text-[var(--accent)]" />
                    <span className="font-mono text-sm font-semibold">{ra.model}</span>
                  </div>
                  {delta !== null && (
                    <span
                      className={`text-xs font-mono px-2 py-0.5 rounded border ${
                        delta > 0
                          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400"
                          : delta < 0
                          ? "border-red-500/30 bg-red-500/10 text-red-400"
                          : "border-[var(--border)]"
                      }`}
                    >
                      Δ Score (B - A): {delta > 0 ? `+${delta}` : delta}
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="p-3 rounded border border-[var(--border)] bg-[var(--bg)] space-y-1.5">
                    <div className="flex justify-between text-[var(--text-muted)] font-mono">
                      <span>Baseline (A)</span>
                      <span>
                        Score: {scoreA ?? "—"} · {ra.latency_ms ?? "—"}ms · {ra.tokens_used ?? "—"} tok
                      </span>
                    </div>
                    <pre className="whitespace-pre-wrap font-sans max-h-48 overflow-y-auto">{ra.response || "—"}</pre>
                  </div>
                  <div className="p-3 rounded border border-[var(--border)] bg-[var(--bg)] space-y-1.5">
                    <div className="flex justify-between text-[var(--text-muted)] font-mono">
                      <span>Candidate (B)</span>
                      <span>
                        Score: {scoreB ?? "—"} · {rb?.latency_ms ?? "—"}ms · {rb?.tokens_used ?? "—"} tok
                      </span>
                    </div>
                    <pre className="whitespace-pre-wrap font-sans max-h-48 overflow-y-auto">{rb?.response || "—"}</pre>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
