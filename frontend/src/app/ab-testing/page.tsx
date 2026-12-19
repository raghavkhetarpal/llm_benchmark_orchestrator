"use client";

import React, { useEffect, useState } from "react";
import { ApiError, ApiResponseMeta, apiRequest } from "@/lib/api";
import {
  ErrorBanner,
  JsonResponseView,
  KeyValueList,
  MONO,
  RequestMetaBar,
  TABLE_CELL,
} from "@/components/UiPrimitives";
import type { JobStatusResponse, ModelSpec } from "@/lib/types";

export default function AbTestingPage() {
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [selectedModels, setSelectedModels] = useState<string[]>([]);
  const [promptA, setPromptA] = useState("Explain Redis Streams XAUTOCLAIM in 2 sentences.");
  const [promptB, setPromptB] = useState("Describe how Redis Streams XAUTOCLAIM recovers crashed worker messages. Limit to 2 sentences.");
  const [category, setCategory] = useState("general");
  const [priority, setPriority] = useState(5);
  const [temperature, setTemperature] = useState("0");
  const [maxTokens, setMaxTokens] = useState(128);

  const [jobA, setJobA] = useState<JobStatusResponse | null>(null);
  const [jobB, setJobB] = useState<JobStatusResponse | null>(null);
  const [comparisonId, setComparisonId] = useState<string | null>(null);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    apiRequest<{ models: ModelSpec[] }>("/models")
      .then(({ data }) => {
        const freeSelectable = (data.models || []).filter(
          (m) => m.free_tier && !m.requires_billing && m.selectable && m.credentials_configured
        );
        setModels(freeSelectable);
        if (freeSelectable.length > 0) setSelectedModels([freeSelectable[0].model_id]);
      })
      .catch((err) => setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err))));
  }, []);

  useEffect(() => {
    if (!jobA || !jobB) return;
    const terminal = new Set(["done", "failed", "completed_with_errors", "cancelled"]);
    if (terminal.has(jobA.status) && terminal.has(jobB.status)) return;

    const timer = setInterval(async () => {
      try {
        const [resA, resB] = await Promise.all([
          apiRequest<JobStatusResponse>(`/benchmark/${jobA.job_id}`),
          apiRequest<JobStatusResponse>(`/benchmark/${jobB.job_id}`),
        ]);
        setJobA(resA.data);
        setJobB(resB.data);
        setMeta(resB.meta);
      } catch (err) {
        setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [jobA, jobB]);

  const toggleModel = (id: string) => {
    setSelectedModels((prev) =>
      prev.includes(id) ? prev.filter((m) => m !== id) : prev.length < 6 ? [...prev, id] : prev
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedModels.length === 0) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<{ comparison_id: string; job_id_a: string; job_id_b: string }>(
        "/benchmark/compare",
        {
          method: "POST",
          body: JSON.stringify({
            prompt_a: promptA.trim(),
            prompt_b: promptB.trim(),
            models: selectedModels,
            category,
            priority,
            temperature: temperature === "" ? null : Number(temperature),
            max_tokens: maxTokens,
          }),
        }
      );
      setComparisonId(res.data.comparison_id);
      setMeta(res.meta);
      const [resA, resB] = await Promise.all([
        apiRequest<JobStatusResponse>(`/benchmark/${res.data.job_id_a}`),
        apiRequest<JobStatusResponse>(`/benchmark/${res.data.job_id_b}`),
      ]);
      setJobA(resA.data);
      setJobB(resB.data);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  };

  const handleReset = () => {
    setPromptA("Explain Redis Streams XAUTOCLAIM in 2 sentences.");
    setPromptB("Describe how Redis Streams XAUTOCLAIM recovers crashed worker messages. Limit to 2 sentences.");
    setCategory("general");
    setPriority(5);
    setTemperature("0");
    setMaxTokens(128);
    setJobA(null);
    setJobB(null);
    setComparisonId(null);
    setMeta(null);
    setError(null);
  };

  return (
    <div>
      <h1>Prompt A/B Testing (POST /benchmark/compare)</h1>
      <form onSubmit={handleSubmit}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
          <label>
            Prompt A
            <textarea rows={3} value={promptA} onChange={(e) => setPromptA(e.target.value)} required disabled={loading} />
          </label>
          <label>
            Prompt B
            <textarea rows={3} value={promptB} onChange={(e) => setPromptB(e.target.value)} required disabled={loading} />
          </label>
        </div>

        <fieldset>
          <legend>Selectable Free-Tier Models</legend>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: "0.35rem" }}>
            {models.map((m) => (
              <label key={m.model_id} style={{ display: "flex", alignItems: "center", gap: "0.4rem", margin: 0 }}>
                <input
                  type="checkbox"
                  checked={selectedModels.includes(m.model_id)}
                  onChange={() => toggleModel(m.model_id)}
                  disabled={loading}
                />
                <span style={MONO}>{m.model_id}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: "0.75rem" }}>
          <label>
            Category
            <input type="text" value={category} onChange={(e) => setCategory(e.target.value)} disabled={loading} />
          </label>
          <label>
            Priority (1-10)
            <input type="number" min={1} max={10} value={priority} onChange={(e) => setPriority(Number(e.target.value))} disabled={loading} />
          </label>
          <label>
            Temperature
            <input type="number" min={0} max={2} step={0.1} value={temperature} onChange={(e) => setTemperature(e.target.value)} disabled={loading} />
          </label>
          <label>
            Max Tokens
            <input type="number" min={32} max={2048} value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} disabled={loading} />
          </label>
        </div>

        <div style={{ display: "flex", gap: "0.75rem" }}>
          <button type="submit" disabled={loading || selectedModels.length === 0}>
            {loading ? "Loading..." : "Submit"}
          </button>
          <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
            Reset
          </button>
        </div>
      </form>

      <RequestMetaBar meta={meta} resultCount={jobA && jobB ? jobA.results.length + jobB.results.length : null} />
      <ErrorBanner error={error} />

      {comparisonId && jobA && jobB && (
        <section>
          <h2>Comparison Result</h2>
          <KeyValueList
            items={[
              { label: "comparison_id", value: comparisonId, mono: true },
              { label: "job_id_a", value: `${jobA.job_id} (${jobA.status})`, mono: true },
              { label: "job_id_b", value: `${jobB.job_id} (${jobB.status})`, mono: true },
            ]}
          />
          <div style={{ overflowX: "auto", marginTop: "1rem" }}>
            <table>
              <thead>
                <tr>
                  <th style={TABLE_CELL}>Variant</th>
                  <th style={TABLE_CELL}>Model</th>
                  <th style={TABLE_CELL}>Latency (ms)</th>
                  <th style={TABLE_CELL}>Tokens</th>
                  <th style={TABLE_CELL}>Score</th>
                  <th style={TABLE_CELL}>Response</th>
                </tr>
              </thead>
              <tbody>
                {[
                  ...jobA.results.map((r) => ({ variant: "A", r })),
                  ...jobB.results.map((r) => ({ variant: "B", r })),
                ].map(({ variant, r }) => (
                  <tr key={`${variant}-${r.model}`}>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{variant}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{r.model}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{r.latency_ms ?? "-"}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{r.tokens_used ?? "-"}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{r.scores?.total ?? "-"}</td>
                    <td style={TABLE_CELL}>{r.response ?? r.error_message ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <JsonResponseView data={{ comparison_id: comparisonId, jobA, jobB }} />
        </section>
      )}
    </div>
  );
}
