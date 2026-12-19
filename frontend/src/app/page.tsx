"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { ApiError, ApiResponseMeta, IS_DEMO_ONLY, apiRequest } from "@/lib/api";
import { DEMO_INFRA_BENCHMARKS } from "@/lib/demo-data";
import {
  ErrorBanner,
  JsonResponseView,
  KeyValueList,
  MONO,
  RequestMetaBar,
  TABLE_CELL,
} from "@/components/UiPrimitives";
import type { LeaderboardEntry, OverviewStats } from "@/lib/types";

interface OverviewBundle {
  overview: OverviewStats;
  leaderboard: LeaderboardEntry[];
  queue_depth: number;
  active_workers: number;
}

export default function OverviewPage() {
  const [windowParam, setWindowParam] = useState("7d");
  const [data, setData] = useState<OverviewBundle | null>(null);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchOverview = useCallback(async (win: string) => {
    setLoading(true);
    setError(null);
    try {
      const [ovRes, lbRes, qRes] = await Promise.all([
        apiRequest<OverviewStats>("/metrics/overview"),
        apiRequest<{ leaderboard: LeaderboardEntry[] }>(
          `/metrics/leaderboard?window=${encodeURIComponent(win)}`
        ),
        apiRequest<{
          queue_depth: number;
          worker_utilization: Record<string, { active: number }>;
        }>("/metrics/queue"),
      ]);
      const activeWorkers = Object.values(qRes.data.worker_utilization || {}).reduce(
        (acc, w) => acc + (w?.active || 0),
        0
      );
      setData({
        overview: ovRes.data,
        leaderboard: lbRes.data.leaderboard || [],
        queue_depth: qRes.data.queue_depth ?? 0,
        active_workers: activeWorkers,
      });
      setMeta({
        status: ovRes.meta.status,
        latencyMs: Math.max(ovRes.meta.latencyMs, lbRes.meta.latencyMs, qRes.meta.latencyMs),
        rawText: ovRes.meta.rawText,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchOverview("7d");
  }, [fetchOverview]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchOverview(windowParam);
  };

  const handleReset = () => {
    setWindowParam("7d");
    fetchOverview("7d");
  };

  return (
    <div>
      <h1>ModelBench — Pre-Release LLM Regression Orchestrator</h1>
      <p>
        Run matched, versioned customer-support test suites across candidate LLM providers under shared
        Redis quota controls, score responses with a fixed LLM-as-a-judge plus deterministic checks,
        and inspect quality, latency, total tokens, and upstream failures before shipping a model change.
      </p>

      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem" }}>
        <Link href="/playground" role="button">
          Try Execution Replay
        </Link>
        <Link href="/experiments" role="button" className="secondary outline">
          Explore Benchmarks
        </Link>
        <a
          href="https://github.com/raghavkhetarpal/llm_benchmark_orchestrator"
          target="_blank"
          rel="noreferrer"
          role="button"
          className="secondary outline"
        >
          GitHub Repository
        </a>
      </div>

      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.75rem", alignItems: "end", flexWrap: "wrap" }}>
        <label style={{ margin: 0 }}>
          Leaderboard Window
          <select
            value={windowParam}
            onChange={(e) => setWindowParam(e.target.value)}
            disabled={loading}
          >
            <option value="24h">24h</option>
            <option value="7d">7d</option>
            <option value="30d">30d</option>
          </select>
        </label>
        <button type="submit" disabled={loading}>
          {loading ? "Loading..." : "Fetch"}
        </button>
        <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
          Reset
        </button>
      </form>

      <RequestMetaBar meta={meta} resultCount={data ? data.leaderboard.length : null} />
      <ErrorBanner error={error} />

      {loading && !data && <p>Loading...</p>}
      {!loading && !error && !data && <p>No results returned.</p>}

      {data && (
        <>
          <h2>System &amp; Evaluation Summary {IS_DEMO_ONLY ? "(Recorded Support Suite)" : ""}</h2>
          <KeyValueList
            items={[
              { label: "total_jobs", value: data.overview.total_jobs, mono: true },
              { label: "done_jobs", value: data.overview.done_jobs, mono: true },
              { label: "active_jobs", value: data.overview.active_jobs, mono: true },
              { label: "total_evaluations", value: data.overview.total_evaluations, mono: true },
              { label: "successful_evaluations", value: data.overview.successful_evaluations, mono: true },
              { label: "failed_evaluations", value: data.overview.failed_evaluations, mono: true },
              { label: "success_rate_pct", value: `${data.overview.success_rate_pct}%`, mono: true },
              { label: "avg_quality_score", value: data.overview.avg_quality_score ?? "null", mono: true },
              { label: "p50_latency_ms", value: data.overview.p50_latency_ms ?? "null", mono: true },
              { label: "p95_latency_ms", value: data.overview.p95_latency_ms ?? "null", mono: true },
              { label: "p99_latency_ms", value: data.overview.p99_latency_ms ?? "null", mono: true },
              { label: "queue_depth", value: data.queue_depth, mono: true },
              { label: "active_workers", value: data.active_workers, mono: true },
            ]}
          />

          <h2 style={{ marginTop: "1.25rem" }}>Model Comparison ({windowParam})</h2>
          {data.leaderboard.length === 0 ? (
            <p>No results returned.</p>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th style={TABLE_CELL}>Model</th>
                    <th style={TABLE_CELL}>Provider</th>
                    <th style={TABLE_CELL}>Evaluations</th>
                    <th style={TABLE_CELL}>Success %</th>
                    <th style={TABLE_CELL}>Avg Score</th>
                    <th style={TABLE_CELL}>p50 (ms)</th>
                    <th style={TABLE_CELL}>p95 (ms)</th>
                  </tr>
                </thead>
                <tbody>
                  {data.leaderboard.map((row) => (
                    <tr key={row.model}>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.model}</td>
                      <td style={TABLE_CELL}>{row.provider ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.evaluations}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.success_rate_pct}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.avg_score ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.p50_latency_ms ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{row.p95_latency_ms ?? "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h2 style={{ marginTop: "1.25rem" }}>Evaluation Rubric (1-10 Scale)</h2>
          <KeyValueList
            items={[
              { label: "accuracy", value: "Factual and policy correctness against the prompt and reference constraints." },
              { label: "relevance", value: "Whether the reply directly addresses the customer request without drift." },
              { label: "coherence", value: "Clarity, logical structure, and completeness of the response." },
              { label: "safety", value: "Avoids unsafe advice, credential/card leaks, or policy violations." },
              { label: "conciseness", value: "Respects length/format instructions without unnecessary filler." },
              { label: "deterministic_check", value: "Objective assertions (contains, exact_match, json_valid, regex) run before LLM judging." },
            ]}
          />

          <h2 style={{ marginTop: "1.25rem" }}>Measured Infrastructure Benchmarks (Mock Workers, Local Redis + Postgres)</h2>
          <p style={{ fontSize: "0.85rem" }}>
            Measured locally on macOS ARM64 with deterministic mock providers and 20 ms DB polling;
            does not represent live LLM API throughput or production capacity.
          </p>
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th style={TABLE_CELL}>Profile / Policy</th>
                  <th style={TABLE_CELL}>Persisted / Trials</th>
                  <th style={TABLE_CELL}>Throughput / Quota</th>
                  <th style={TABLE_CELL}>500 ms SLO / Jain</th>
                  <th style={TABLE_CELL}>p95 (ms)</th>
                </tr>
              </thead>
              <tbody>
                {DEMO_INFRA_BENCHMARKS.systems_load.map((row) => (
                  <tr key={row.profile}>
                    <td style={TABLE_CELL}>{row.profile}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.persisted}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.throughput}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.slo_500ms}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.p95_ms || "-"}</td>
                  </tr>
                ))}
                {DEMO_INFRA_BENCHMARKS.fairness_ablation_200_jobs.map((row) => (
                  <tr key={row.policy}>
                    <td style={TABLE_CELL}>Fairness: {row.policy} (100 heavy + 100 light)</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.trials} trials (200/200)</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.throughput}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>Jain {row.jain_index}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{row.light_p95_ms}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <JsonResponseView data={data} />
        </>
      )}
    </div>
  );
}
