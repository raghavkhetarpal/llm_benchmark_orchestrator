"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ApiError, ApiResponseMeta, apiRequest } from "@/lib/api";
import {
  ErrorBanner,
  JsonResponseView,
  MONO,
  RequestMetaBar,
  TABLE_CELL,
} from "@/components/UiPrimitives";
import type { LeaderboardEntry } from "@/lib/types";

export default function LeaderboardPage() {
  const [windowParam, setWindowParam] = useState("7d");
  const [category, setCategory] = useState("");
  const [rows, setRows] = useState<LeaderboardEntry[]>([]);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchLeaderboard = useCallback(async (win: string, cat: string) => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ window: win });
      if (cat.trim()) qs.set("category", cat.trim());
      const res = await apiRequest<{ leaderboard: LeaderboardEntry[] }>(
        `/metrics/leaderboard?${qs.toString()}`
      );
      setRows(res.data.leaderboard || []);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchLeaderboard("7d", "");
  }, [fetchLeaderboard]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchLeaderboard(windowParam, category);
  };

  const handleReset = () => {
    setWindowParam("7d");
    setCategory("");
    fetchLeaderboard("7d", "");
  };

  return (
    <div>
      <h1>Leaderboard (GET /metrics/leaderboard)</h1>
      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.75rem", alignItems: "end", flexWrap: "wrap" }}>
        <label style={{ margin: 0 }}>
          Window
          <select value={windowParam} onChange={(e) => setWindowParam(e.target.value)} disabled={loading}>
            <option value="24h">24h</option>
            <option value="7d">7d</option>
            <option value="30d">30d</option>
          </select>
        </label>
        <label style={{ margin: 0 }}>
          Category (optional)
          <input type="text" value={category} onChange={(e) => setCategory(e.target.value)} placeholder="e.g. coding" disabled={loading} />
        </label>
        <button type="submit" disabled={loading}>
          {loading ? "Loading..." : "Fetch"}
        </button>
        <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
          Reset
        </button>
      </form>

      <RequestMetaBar meta={meta} resultCount={rows.length} />
      <ErrorBanner error={error} />

      {loading && rows.length === 0 ? (
        <p>Loading...</p>
      ) : rows.length === 0 ? (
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
                <th style={TABLE_CELL}>Win %</th>
                <th style={TABLE_CELL}>p50 (ms)</th>
                <th style={TABLE_CELL}>p95 (ms)</th>
                <th style={TABLE_CELL}>p99 (ms)</th>
                <th style={TABLE_CELL}>Avg Tokens</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.model}>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.model}</td>
                  <td style={TABLE_CELL}>{r.provider ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.evaluations}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.success_rate_pct}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.avg_score ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.win_rate_pct}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.p50_latency_ms ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.p95_latency_ms ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.p99_latency_ms ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{r.avg_tokens ?? "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <JsonResponseView data={{ window: windowParam, category: category || null, leaderboard: rows }} />
    </div>
  );
}
