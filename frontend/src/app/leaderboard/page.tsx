"use client";

import React, { useEffect, useState } from "react";
import {
  CartesianGrid,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { LeaderboardEntry, ModelSpec } from "@/lib/types";

export default function LeaderboardPage() {
  const { demoMode } = useAppContext();
  const [entries, setEntries] = useState<LeaderboardEntry[]>([]);
  const [models, setModels] = useState<Record<string, ModelSpec>>({});
  const [windowFilter, setWindowFilter] = useState("7d");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [providerFilter, setProviderFilter] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    apiFetch<{ models: ModelSpec[] }>("/models")
      .then((res) => {
        const map: Record<string, ModelSpec> = {};
        res.models.forEach((m) => (map[m.model_id] = m));
        setModels(map);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    setLoading(true);
    const url = demoMode
      ? "/demo/leaderboard"
      : `/metrics/leaderboard?window=${windowFilter}${categoryFilter ? `&category=${categoryFilter}` : ""}`;
    apiFetch<{ leaderboard: LeaderboardEntry[] }>(url)
      .then((res) => setEntries(res.leaderboard))
      .catch(() => setEntries([]))
      .finally(() => setLoading(false));
  }, [demoMode, windowFilter, categoryFilter]);

  const filtered = entries.filter((e) => {
    const prov = e.provider || models[e.model]?.provider || "";
    return !providerFilter || prov === providerFilter;
  });

  const scatterData = filtered
    .filter((e) => e.avg_score !== null && e.p50_latency_ms !== null)
    .map((e) => ({
      name: e.model,
      x: e.p50_latency_ms || 0,
      y: e.avg_score || 0,
      z: e.evaluations,
    }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Model Leaderboard</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Aggregated quality, win rate, reliability, and latency percentiles. Only fixed models on comparable workloads are ranked here (dynamic routers such as <code className="font-mono text-xs">openrouter/free</code> are excluded).
          </p>
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          <select
            value={windowFilter}
            onChange={(e) => setWindowFilter(e.target.value)}
            className="rounded border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5"
          >
            <option value="1h">Last 1h</option>
            <option value="24h">Last 24h</option>
            <option value="7d">Last 7d</option>
            <option value="30d">Last 30d</option>
          </select>
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="rounded border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5"
          >
            <option value="">All Categories</option>
            <option value="coding">Coding</option>
            <option value="mathematical_reasoning">Math</option>
            <option value="logical_reasoning">Logic</option>
            <option value="general_knowledge">General</option>
            <option value="summarization">Summarization</option>
            <option value="structured_output">Structured JSON</option>
          </select>
          <select
            value={providerFilter}
            onChange={(e) => setProviderFilter(e.target.value)}
            className="rounded border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5"
          >
            <option value="">All Providers</option>
            <option value="groq">Groq</option>
            <option value="gemini">Gemini</option>
            <option value="openrouter">OpenRouter</option>
          </select>
        </div>
      </div>

      {/* Table */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] overflow-x-auto">
        {loading ? (
          <div className="py-10 text-center text-sm text-[var(--text-muted)]">Loading leaderboard...</div>
        ) : filtered.length === 0 ? (
          <div className="py-10 text-center text-sm text-[var(--text-muted)]">
            No comparable evaluation results for the selected filters yet.
          </div>
        ) : (
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--text-muted)]">
                <th className="py-2 pr-4">Model</th>
                <th className="py-2 px-2">Provider</th>
                <th className="py-2 px-2">Avg Score</th>
                <th className="py-2 px-2">Win Rate</th>
                <th className="py-2 px-2">Tie Rate</th>
                <th className="py-2 px-2">Evals (N)</th>
                <th className="py-2 px-2">Success</th>
                <th className="py-2 px-2">p50</th>
                <th className="py-2 px-2">p95</th>
                <th className="py-2 px-2">p99</th>
                <th className="py-2 pl-2">Avg Tokens</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((row) => {
                const prov = row.provider || models[row.model]?.provider || "—";
                return (
                  <tr key={row.model} className="border-b border-[var(--border)]/50 font-mono">
                    <td className="py-2.5 pr-4 font-semibold">{row.model}</td>
                    <td className="py-2.5 px-2 capitalize text-[var(--text-muted)]">{prov}</td>
                    <td className="py-2.5 px-2 font-semibold">{row.avg_score ?? "—"}</td>
                    <td className="py-2.5 px-2 text-emerald-400">{row.win_rate_pct}%</td>
                    <td className="py-2.5 px-2">{row.tie_rate_pct}%</td>
                    <td className="py-2.5 px-2">{row.evaluations}</td>
                    <td className="py-2.5 px-2">{row.success_rate_pct}%</td>
                    <td className="py-2.5 px-2">{row.p50_latency_ms != null ? `${row.p50_latency_ms}ms` : "—"}</td>
                    <td className="py-2.5 px-2">{row.p95_latency_ms != null ? `${row.p95_latency_ms}ms` : "—"}</td>
                    <td className="py-2.5 px-2">{row.p99_latency_ms != null ? `${row.p99_latency_ms}ms` : "—"}</td>
                    <td className="py-2.5 pl-2">{row.avg_tokens ?? "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* Quality vs Latency Scatter */}
      {scatterData.length > 0 && (
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <h2 className="text-sm font-medium mb-1">Quality vs. Median Latency (Pareto Frontier)</h2>
          <p className="text-xs text-[var(--text-muted)] mb-3">
            Top-left models achieve higher judge quality at lower p50 latency. Bubble size reflects sample count N.
          </p>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 20, bottom: 10, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                <XAxis type="number" dataKey="x" name="p50 Latency" unit="ms" tick={{ fill: "#a1a1aa", fontSize: 11 }} />
                <YAxis type="number" dataKey="y" name="Avg Score" domain={[0, 10]} tick={{ fill: "#a1a1aa", fontSize: 11 }} />
                <ZAxis type="number" dataKey="z" range={[60, 260]} name="Evaluations" />
                <Tooltip cursor={{ strokeDasharray: "3 3" }} />
                <Scatter name="Models" data={scatterData} fill="#3b82f6" />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  );
}
