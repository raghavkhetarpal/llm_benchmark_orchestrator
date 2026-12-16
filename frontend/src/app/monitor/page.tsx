"use client";

import React, { useEffect, useState } from "react";
import { Activity, Database, Radio, Server, ShieldAlert } from "lucide-react";
import { WS_BASE, apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { LifecycleEvent, MetricsSnapshot } from "@/lib/types";

const PIPELINE_STAGES = [
  "Submitted",
  "Queued",
  "Dispatched",
  "Executing",
  "Evaluating",
  "Persisted",
  "Completed",
];

export default function LiveMonitorPage() {
  const { demoMode } = useAppContext();
  const [wsStatus, setWsStatus] = useState<"connecting" | "connected" | "disconnected">("connecting");
  const [snapshot, setSnapshot] = useState<MetricsSnapshot | null>(null);
  const [health, setHealth] = useState<{ status: string; postgres: string; redis: string } | null>(null);
  const [events, setEvents] = useState<LifecycleEvent[]>([]);
  const [dlqCount, setDlqCount] = useState<number>(0);

  useEffect(() => {
    apiFetch<{ status: string; postgres: string; redis: string }>("/health")
      .then(setHealth)
      .catch(() => {});

    if (demoMode) {
      setWsStatus("connected");
      apiFetch<{ events: LifecycleEvent[] }>("/demo/events")
        .then((r) => setEvents(r.events))
        .catch(() => {});
      return;
    }

    apiFetch<{ events: LifecycleEvent[] }>("/metrics/events")
      .then((r) => setEvents(r.events))
      .catch(() => {});
    apiFetch<{ count: number }>("/metrics/dlq")
      .then((r) => setDlqCount(r.count))
      .catch(() => {});

    let ws: WebSocket | null = null;
    let cancelled = false;

    const connect = () => {
      if (cancelled) return;
      setWsStatus("connecting");
      ws = new WebSocket(WS_BASE);
      ws.onopen = () => setWsStatus("connected");
      ws.onmessage = (evt) => {
        try {
          const data: MetricsSnapshot = JSON.parse(evt.data);
          setSnapshot(data);
          setDlqCount(data.dead_letter_count);
          if (data.recent_events) setEvents(data.recent_events);
        } catch {
          // ignore
        }
      };
      ws.onclose = () => {
        setWsStatus("disconnected");
        if (!cancelled) setTimeout(connect, 3000);
      };
    };

    connect();
    return () => {
      cancelled = true;
      ws?.close();
    };
  }, [demoMode]);

  const latestStage = events[0]?.stage;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Live Infrastructure Monitor</h1>
          <p className="text-sm text-[var(--text-muted)]">
            Real-time Redis Streams & priority queue depth, semaphore-bounded worker pools, provider rate-limit budgets, and lifecycle events.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs font-mono">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded border ${
              wsStatus === "connected"
                ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400"
                : "border-amber-500/30 bg-amber-500/10 text-amber-400"
            }`}
          >
            <Radio className="h-3.5 w-3.5" />
            <span>WS: {wsStatus}</span>
          </span>
          <span className="px-2.5 py-1 rounded border border-[var(--border)]">
            PG: {health?.postgres ?? "—"}
          </span>
          <span className="px-2.5 py-1 rounded border border-[var(--border)]">
            Redis: {health?.redis ?? "—"}
          </span>
        </div>
      </div>

      {/* Job Lifecycle Pipeline */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-[var(--text-muted)] mb-3">
          Execution Pipeline Lifecycle
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {PIPELINE_STAGES.map((st, idx) => {
            const active = latestStage === st;
            return (
              <React.Fragment key={st}>
                <div
                  className={`px-3 py-1.5 rounded border text-xs font-mono ${
                    active
                      ? "border-[var(--accent)] bg-[var(--accent-muted)] text-[var(--accent)] font-semibold"
                      : "border-[var(--border)] bg-[var(--surface-elevated)] text-[var(--text-muted)]"
                  }`}
                >
                  {st}
                </div>
                {idx < PIPELINE_STAGES.length - 1 && (
                  <span className="text-[var(--text-muted)] text-xs">→</span>
                )}
              </React.Fragment>
            );
          })}
        </div>
      </div>

      {/* Metrics Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Queue Depth</span>
            <Activity className="h-4 w-4" />
          </div>
          <div className="text-2xl font-mono font-semibold mt-1">{snapshot?.queue_depth ?? 0}</div>
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Active Workers</span>
            <Server className="h-4 w-4" />
          </div>
          <div className="text-2xl font-mono font-semibold mt-1">
            {Object.values(snapshot?.worker_utilization || {}).reduce((a, b) => a + b, 0)}
          </div>
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Dead Letter Queue</span>
            <ShieldAlert className="h-4 w-4 text-amber-400" />
          </div>
          <div className="text-2xl font-mono font-semibold mt-1">{dlqCount}</div>
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between text-xs text-[var(--text-muted)]">
            <span>Last Snapshot</span>
            <Database className="h-4 w-4" />
          </div>
          <div className="text-sm font-mono mt-2">
            {snapshot?.ts ? new Date(snapshot.ts).toLocaleTimeString() : "Waiting..."}
          </div>
        </div>
      </div>

      {/* Worker Pool Utilization + Quota */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <h2 className="text-sm font-medium">Worker Pool Active Slots</h2>
          {snapshot && Object.keys(snapshot.worker_utilization).length > 0 ? (
            <div className="space-y-2">
              {Object.entries(snapshot.worker_utilization).map(([model, active]) => (
                <div key={model} className="space-y-1">
                  <div className="flex justify-between text-xs font-mono">
                    <span>{model}</span>
                    <span>{active} active</span>
                  </div>
                  <div className="h-1.5 rounded bg-[var(--surface-elevated)] overflow-hidden">
                    <div
                      className="h-full bg-[var(--accent)] transition-all"
                      style={{ width: `${Math.min(100, active * 25)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-[var(--text-muted)] py-6 text-center">
              Waiting for WebSocket telemetry...
            </div>
          )}
        </div>

        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <h2 className="text-sm font-medium">Provider Rate-Limit & Quota Status</h2>
          {snapshot?.quota_status ? (
            <div className="space-y-2">
              {Object.entries(snapshot.quota_status).map(([prov, q]) => (
                <div
                  key={prov}
                  className="p-2.5 rounded border border-[var(--border)] bg-[var(--surface-elevated)] flex items-center justify-between text-xs font-mono"
                >
                  <div>
                    <div className="font-semibold capitalize">{prov}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      RPM: {q.rpm_used}/{q.rpm_limit} · RPD: {q.rpd_used}/{q.rpd_limit ?? "∞"}
                    </div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded border ${
                      q.status === "healthy"
                        ? "border-emerald-500/30 text-emerald-400"
                        : "border-amber-500/30 text-amber-400"
                    }`}
                  >
                    {q.status}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-[var(--text-muted)] py-6 text-center">No quota telemetry yet.</div>
          )}
        </div>
      </div>

      {/* Live Event Feed */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
        <h2 className="text-sm font-medium">Live Backend Event Feed</h2>
        {events.length > 0 ? (
          <div className="space-y-1.5 max-h-64 overflow-y-auto font-mono text-xs">
            {events.map((ev, i) => (
              <div
                key={`${ev.job_id}-${ev.stage}-${i}`}
                className="p-2 rounded border border-[var(--border)]/60 bg-[var(--bg)] flex flex-wrap items-center justify-between gap-2"
              >
                <div className="flex items-center gap-2">
                  <span className="text-[var(--text-muted)]">
                    {new Date(ev.ts).toLocaleTimeString()}
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-[var(--accent-muted)] text-[var(--accent)]">
                    {ev.stage}
                  </span>
                  <span>{ev.model || "job"}</span>
                  <span className="text-[var(--text-muted)]">{ev.detail}</span>
                </div>
                <span className="text-[11px] text-[var(--text-muted)]">{ev.job_id.slice(0, 8)}</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-xs text-[var(--text-muted)] py-6 text-center">
            No lifecycle events recorded yet. Submit a job in Playground to watch live dispatch events.
          </div>
        )}
      </div>
    </div>
  );
}
