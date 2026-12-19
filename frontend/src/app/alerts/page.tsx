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
import type { AlertItem } from "@/lib/types";

export default function AlertsPage() {
  const [modelFilter, setModelFilter] = useState("");
  const [limit, setLimit] = useState(50);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchAlerts = useCallback(async (model: string, lim: number) => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: String(lim) });
      if (model.trim()) qs.set("model", model.trim());
      const res = await apiRequest<{ alerts: AlertItem[] }>(`/alerts?${qs.toString()}`);
      setAlerts(res.data.alerts || []);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchAlerts("", 50);
  }, [fetchAlerts]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchAlerts(modelFilter, limit);
  };

  const handleReset = () => {
    setModelFilter("");
    setLimit(50);
    fetchAlerts("", 50);
  };

  return (
    <div>
      <h1>Regression Alerts (GET /alerts)</h1>
      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.75rem", alignItems: "end", flexWrap: "wrap" }}>
        <label style={{ margin: 0 }}>
          Model (optional)
          <input type="text" value={modelFilter} onChange={(e) => setModelFilter(e.target.value)} disabled={loading} />
        </label>
        <label style={{ margin: 0 }}>
          Limit
          <input type="number" min={1} max={100} value={limit} onChange={(e) => setLimit(Number(e.target.value))} disabled={loading} />
        </label>
        <button type="submit" disabled={loading}>
          {loading ? "Loading..." : "Fetch"}
        </button>
        <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
          Reset
        </button>
      </form>

      <RequestMetaBar meta={meta} resultCount={alerts.length} />
      <ErrorBanner error={error} />

      {loading && alerts.length === 0 ? (
        <p>Loading...</p>
      ) : alerts.length === 0 ? (
        <p>No results returned.</p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={TABLE_CELL}>Model</th>
                <th style={TABLE_CELL}>Category</th>
                <th style={TABLE_CELL}>Metric</th>
                <th style={TABLE_CELL}>Window Avg</th>
                <th style={TABLE_CELL}>Current</th>
                <th style={TABLE_CELL}>Delta %</th>
                <th style={TABLE_CELL}>Severity</th>
                <th style={TABLE_CELL}>Fired At</th>
              </tr>
            </thead>
            <tbody>
              {alerts.map((a) => (
                <tr key={a.alert_id}>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.model}</td>
                  <td style={TABLE_CELL}>{a.category}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.metric}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.window_avg}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.current_val}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.delta_pct}%</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.severity}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{a.fired_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <JsonResponseView data={{ alerts }} />
    </div>
  );
}
