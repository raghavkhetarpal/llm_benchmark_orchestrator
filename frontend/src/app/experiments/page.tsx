"use client";

import React, { useEffect, useState } from "react";
import { Download, FlaskConical, Loader2, Play, Upload } from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { ExperimentRecord, ModelSpec } from "@/lib/types";

interface DatasetInfo {
  id: string;
  name: string;
  description: string;
  category: string;
  license: string;
  item_count: number;
  items: Array<{ prompt: string; category: string }>;
}

interface ExperimentDetail {
  experiment: ExperimentRecord;
  jobs: Array<{ job_id: string; prompt: string; category: string; status: string; avg_score?: number | null }>;
  model_summary: Array<{
    model: string;
    evaluations: number;
    successes: number;
    avg_score: number | null;
    avg_latency_ms: number | null;
    avg_tokens: number | null;
  }>;
}

export default function ExperimentsPage() {
  const { demoMode } = useAppContext();
  const [datasets, setDatasets] = useState<DatasetInfo[]>([]);
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [experiments, setExperiments] = useState<ExperimentRecord[]>([]);
  const [selectedExp, setSelectedExp] = useState<ExperimentDetail | null>(null);

  const [name, setName] = useState("Core Multi-Model Eval");
  const [datasetId, setDatasetId] = useState("math-and-logic");
  const [customContent, setCustomContent] = useState("");
  const [useCustom, setUseCustom] = useState(false);
  const [selectedModels, setSelectedModels] = useState<string[]>(["qwen/qwen3.8-27b", "gemini-3.5-flash-lite"]);
  const [validatedItems, setValidatedItems] = useState<Array<{ prompt: string; category: string }> | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadAll = async () => {
    try {
      const [ds, md] = await Promise.all([
        apiFetch<{ datasets: DatasetInfo[] }>("/datasets"),
        apiFetch<{ models: ModelSpec[] }>("/models"),
      ]);
      setDatasets(ds.datasets);
      setModels(md.models);

      if (demoMode) {
        const ex = await apiFetch<{ experiments: ExperimentRecord[] }>("/demo/experiments");
        setExperiments(ex.experiments);
      } else {
        const ex = await apiFetch<{ experiments: ExperimentRecord[] }>("/experiments");
        setExperiments(ex.experiments);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load experiments");
    }
  };

  useEffect(() => {
    loadAll();
  }, [demoMode]);

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setCustomContent(String(reader.result || ""));
      setUseCustom(true);
      setValidatedItems(null);
    };
    reader.readAsText(file);
  };

  const handleValidate = async () => {
    setError(null);
    try {
      const res = await apiFetch<{ valid: boolean; items: Array<{ prompt: string; category: string }> }>(
        "/experiments/validate",
        { method: "POST", body: JSON.stringify({ content: customContent, format: "auto" }) }
      );
      setValidatedItems(res.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Dataset validation failed");
    }
  };

  const handleCreate = async () => {
    setError(null);
    setSubmitting(true);
    try {
      if (demoMode) {
        setError("Switch to Live Mode in the sidebar to run new batch experiments.");
        return;
      }
      const payload: Record<string, unknown> = {
        name,
        models: selectedModels,
      };
      if (useCustom) {
        if (!validatedItems) {
          const valRes = await apiFetch<{ items: Array<{ prompt: string; category: string }> }>(
            "/experiments/validate",
            { method: "POST", body: JSON.stringify({ content: customContent, format: "auto" }) }
          );
          payload.items = valRes.items;
        } else {
          payload.items = validatedItems;
        }
      } else {
        payload.dataset_id = datasetId;
      }

      const created = await apiFetch<ExperimentRecord>("/experiments", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      await loadAll();
      const detail = await apiFetch<ExperimentDetail>(`/experiments/${created.experiment_id}`);
      setSelectedExp(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create experiment");
    } finally {
      setSubmitting(false);
    }
  };

  const inspectExperiment = async (id: string) => {
    if (demoMode) return;
    try {
      const detail = await apiFetch<ExperimentDetail>(`/experiments/${id}`);
      setSelectedExp(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load experiment details");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Batch Benchmark Experiments</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Evaluate models across multi-prompt datasets (built-in suites or CSV/JSON uploads) with free-tier quota safeguards.
        </p>
      </div>

      {error && (
        <div className="p-3 rounded-md border border-red-500/40 bg-red-500/10 text-red-400 text-sm">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Create Experiment */}
        <div className="lg:col-span-2 p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-4">
          <div className="flex items-center gap-2 text-sm font-medium">
            <FlaskConical className="h-4 w-4 text-[var(--accent)]" />
            <span>New Batch Experiment</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-[var(--text-muted)] mb-1">Experiment Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs text-[var(--text-muted)] mb-1">Dataset Source</label>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => setUseCustom(false)}
                  className={`flex-1 py-1.5 rounded text-xs border ${
                    !useCustom ? "border-[var(--accent)] bg-[var(--accent-muted)]" : "border-[var(--border)]"
                  }`}
                >
                  Built-in Suite
                </button>
                <button
                  type="button"
                  onClick={() => setUseCustom(true)}
                  className={`flex-1 py-1.5 rounded text-xs border ${
                    useCustom ? "border-[var(--accent)] bg-[var(--accent-muted)]" : "border-[var(--border)]"
                  }`}
                >
                  CSV / JSON Upload
                </button>
              </div>
            </div>
          </div>

          {!useCustom ? (
            <div className="space-y-2">
              <select
                value={datasetId}
                onChange={(e) => setDatasetId(e.target.value)}
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] px-3 py-2 text-sm"
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} — {d.category}
                  </option>
                ))}
              </select>
              {datasets.find((d) => d.id === datasetId) && (
                <p className="text-xs text-[var(--text-muted)]">
                  {datasets.find((d) => d.id === datasetId)?.description} (
                  {datasets.find((d) => d.id === datasetId)?.license})
                </p>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs text-[var(--text-muted)]">
                  Paste CSV (header: prompt,category) or JSON array, or upload a file:
                </span>
                <label className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded border border-[var(--border)] text-xs cursor-pointer hover:bg-[var(--surface-elevated)]">
                  <Upload className="h-3.5 w-3.5" />
                  <span>Choose File</span>
                  <input type="file" accept=".csv,.json" onChange={handleFileUpload} className="hidden" />
                </label>
              </div>
              <textarea
                rows={4}
                value={customContent}
                onChange={(e) => {
                  setCustomContent(e.target.value);
                  setValidatedItems(null);
                }}
                placeholder='[{"prompt": "Explain CAP theorem", "category": "general"}]'
                className="w-full rounded border border-[var(--border)] bg-[var(--bg)] p-2.5 text-xs font-mono"
              />
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  onClick={handleValidate}
                  className="px-3 py-1 rounded border border-[var(--border)] text-xs hover:bg-[var(--surface-elevated)]"
                >
                  Validate & Preview
                </button>
                {validatedItems && (
                  <span className="text-xs text-emerald-400">
                    Validated {validatedItems.length} prompts
                  </span>
                )}
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs text-[var(--text-muted)] mb-1.5">
              Target Models ({selectedModels.length} selected)
            </label>
            <div className="flex flex-wrap gap-1.5">
              {models
                .filter((m) => m.selectable)
                .map((m) => {
                  const active = selectedModels.includes(m.model_id);
                  return (
                    <button
                      key={m.model_id}
                      type="button"
                      onClick={() =>
                        setSelectedModels((prev) =>
                          prev.includes(m.model_id)
                            ? prev.filter((x) => x !== m.model_id)
                            : [...prev, m.model_id]
                        )
                      }
                      className={`px-2.5 py-1 rounded text-xs font-mono border ${
                        active
                          ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--accent)]"
                          : "border-[var(--border)] text-[var(--text-muted)]"
                      }`}
                    >
                      {m.model_id}
                    </button>
                  );
                })}
            </div>
          </div>

          <button
            onClick={handleCreate}
            disabled={submitting || selectedModels.length === 0}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-50"
          >
            {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
            <span>Start Batch Experiment</span>
          </button>
        </div>

        {/* Experiment List */}
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <h2 className="text-sm font-medium">Experiments</h2>
          {experiments.length === 0 ? (
            <p className="text-xs text-[var(--text-muted)] py-6 text-center">No experiments yet.</p>
          ) : (
            <div className="space-y-2 max-h-[340px] overflow-y-auto">
              {experiments.map((e) => (
                <button
                  key={e.experiment_id}
                  onClick={() => inspectExperiment(e.experiment_id)}
                  className="w-full text-left p-2.5 rounded border border-[var(--border)] hover:bg-[var(--surface-elevated)] space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium truncate">{e.name}</span>
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-[var(--border)]">
                      {e.status}
                    </span>
                  </div>
                  <div className="text-[11px] text-[var(--text-muted)]">
                    {e.completed_evaluations ?? 0}/{e.total_evaluations} evals · avg{" "}
                    {e.avg_score ?? "—"}
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Selected Experiment Detail */}
      {selectedExp && (
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold">{selectedExp.experiment.name}</h2>
              <p className="text-xs text-[var(--text-muted)]">
                Dataset: {selectedExp.experiment.dataset_name} · Status: {selectedExp.experiment.status}
              </p>
            </div>
            <div className="flex gap-2">
              <button
                onClick={() => inspectExperiment(selectedExp.experiment.experiment_id)}
                className="px-3 py-1.5 rounded border border-[var(--border)] text-xs hover:bg-[var(--surface-elevated)]"
              >
                Refresh
              </button>
              <a
                href={`${API_BASE}/experiments/${selectedExp.experiment.experiment_id}/export?format=csv`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded border border-[var(--border)] text-xs hover:bg-[var(--surface-elevated)]"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Export CSV</span>
              </a>
            </div>
          </div>

          {selectedExp.model_summary.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left border-collapse">
                <thead>
                  <tr className="border-b border-[var(--border)] text-[var(--text-muted)]">
                    <th className="py-2 pr-4">Model</th>
                    <th className="py-2 px-3">Evals</th>
                    <th className="py-2 px-3">Successes</th>
                    <th className="py-2 px-3">Avg Score</th>
                    <th className="py-2 px-3">Avg Latency</th>
                    <th className="py-2 pl-3">Avg Tokens</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedExp.model_summary.map((ms) => (
                    <tr key={ms.model} className="border-b border-[var(--border)]/50 font-mono">
                      <td className="py-2 pr-4">{ms.model}</td>
                      <td className="py-2 px-3">{ms.evaluations}</td>
                      <td className="py-2 px-3">{ms.successes}</td>
                      <td className="py-2 px-3 font-semibold">{ms.avg_score ?? "—"}</td>
                      <td className="py-2 px-3">{ms.avg_latency_ms ? `${ms.avg_latency_ms} ms` : "—"}</td>
                      <td className="py-2 pl-3">{ms.avg_tokens ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
