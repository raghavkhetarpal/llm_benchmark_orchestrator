"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ApiError, ApiResponseMeta, apiRequest } from "@/lib/api";
import {
  ErrorBanner,
  JsonResponseView,
  KeyValueList,
  MONO,
  RequestMetaBar,
  TABLE_CELL,
} from "@/components/UiPrimitives";
import type { LifecycleEvent } from "@/lib/types";

interface MonitorBundle {
  queue: {
    queue_depth: number;
    jobs_by_priority: Record<string, number>;
    dead_letter_count: number;
    worker_utilization: Record<string, { active: number; capacity: number; utilization_pct: number }>;
  };
  quota: Record<
    string,
    {
      rpm_used: number;
      rpm_limit: number;
      tpm_used: number;
      tpm_limit?: number | null;
      rpd_used: number;
      rpd_limit?: number | null;
      cooldown_remaining_s: number;
      status: string;
    }
  >;
  events: LifecycleEvent[];
}

export default function MonitorPage() {
  const [limit, setLimit] = useState(20);
  const [bundle, setBundle] = useState<MonitorBundle | null>(null);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchMonitor = useCallback(async (evLimit: number) => {
    setLoading(true);
    setError(null);
    try {
      const [qRes, quotaRes, evRes] = await Promise.all([
        apiRequest<MonitorBundle["queue"]>("/metrics/queue"),
        apiRequest<{ providers: MonitorBundle["quota"] }>("/metrics/quota"),
        apiRequest<{ events: LifecycleEvent[] }>(`/metrics/events?limit=${evLimit}`),
      ]);
      setBundle({
        queue: qRes.data,
        quota: quotaRes.data.providers || {},
        events: evRes.data.events || [],
      });
      setMeta(qRes.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchMonitor(20);
  }, [fetchMonitor]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchMonitor(limit);
  };

  const handleReset = () => {
    setLimit(20);
    fetchMonitor(20);
  };

  return (
    <div>
      <h1>Live Monitor (/metrics/queue, /metrics/quota, /metrics/events)</h1>
      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.75rem", alignItems: "end" }}>
        <label style={{ margin: 0 }}>
          Events Limit
          <input type="number" min={1} max={100} value={limit} onChange={(e) => setLimit(Number(e.target.value))} disabled={loading} />
        </label>
        <button type="submit" disabled={loading}>
          {loading ? "Loading..." : "Fetch"}
        </button>
        <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
          Reset
        </button>
      </form>

      <RequestMetaBar meta={meta} resultCount={bundle ? bundle.events.length : null} />
      <ErrorBanner error={error} />

      {loading && !bundle && <p>Loading...</p>}

      {bundle && (
        <>
          <h2>Queue Summary</h2>
          <KeyValueList
            items={[
              { label: "queue_depth", value: bundle.queue.queue_depth, mono: true },
              { label: "dead_letter_count", value: bundle.queue.dead_letter_count, mono: true },
              { label: "jobs_by_priority", value: JSON.stringify(bundle.queue.jobs_by_priority), mono: true },
            ]}
          />

          <h2 style={{ marginTop: "1rem" }}>Provider Quotas</h2>
          <table>
            <thead>
              <tr>
                <th style={TABLE_CELL}>Provider</th>
                <th style={TABLE_CELL}>Status</th>
                <th style={TABLE_CELL}>RPM</th>
                <th style={TABLE_CELL}>TPM</th>
                <th style={TABLE_CELL}>RPD</th>
                <th style={TABLE_CELL}>Cooldown (s)</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(bundle.quota).map(([prov, q]) => (
                <tr key={prov}>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{prov}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{q.status}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{q.rpm_used}/{q.rpm_limit}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{q.tpm_used}/{q.tpm_limit ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{q.rpd_used}/{q.rpd_limit ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{q.cooldown_remaining_s}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h2 style={{ marginTop: "1rem" }}>Recent Lifecycle Events</h2>
          {bundle.events.length === 0 ? (
            <p>No results returned.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th style={TABLE_CELL}>Timestamp</th>
                  <th style={TABLE_CELL}>Stage</th>
                  <th style={TABLE_CELL}>Job ID</th>
                  <th style={TABLE_CELL}>Model</th>
                  <th style={TABLE_CELL}>Detail</th>
                </tr>
              </thead>
              <tbody>
                {bundle.events.map((ev, i) => (
                  <tr key={`${ev.ts}-${ev.job_id}-${i}`}>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{ev.ts}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{ev.stage}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{ev.job_id}</td>
                    <td style={{ ...TABLE_CELL, ...MONO }}>{ev.model ?? "-"}</td>
                    <td style={TABLE_CELL}>{ev.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          <JsonResponseView data={bundle} />
        </>
      )}
    </div>
  );
}
