"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { AlertItem } from "@/lib/types";

interface TrendPoint {
  model: string;
  category: string;
  job_id: string;
  total: number;
  created_at: string;
}

export default function AlertsPage() {
  const { demoMode } = useAppContext();
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [trends, setTrends] = useState<TrendPoint[]>([]);

  useEffect(() => {
    if (demoMode) {
      apiFetch<{ alerts: AlertItem[] }>("/demo/alerts")
        .then((r) => setAlerts(r.alerts))
        .catch(() => {});
      setTrends([]);
    } else {
      apiFetch<{ alerts: AlertItem[] }>("/alerts?limit=50")
        .then((r) => setAlerts(r.alerts))
        .catch(() => {});
      apiFetch<{ trends: TrendPoint[] }>("/metrics/trends?limit=80")
        .then((r) => setTrends(r.trends))
        .catch(() => {});
    }
  }, [demoMode]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Regression Monitoring</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Category-aware sliding-window detector (default window=10, threshold=10%) comparing recent scores against rolling baselines within the same task category.
        </p>
      </div>

      {trends.length > 0 && (
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <h2 className="text-sm font-medium mb-2">Recent Quality Score Trend</h2>
          <div className="h-60">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={trends}>
                <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                <XAxis
                  dataKey="created_at"
                  tickFormatter={(v) => new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                  tick={{ fill: "#a1a1aa", fontSize: 11 }}
                />
                <YAxis domain={[0, 10]} tick={{ fill: "#a1a1aa", fontSize: 11 }} />
                <Tooltip />
                <Line type="monotone" dataKey="total" stroke="#3b82f6" dot={{ r: 3 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <h2 className="text-sm font-medium mb-3">Detected Quality Drops</h2>
        {alerts.length === 0 ? (
          <div className="py-8 text-center text-sm text-[var(--text-muted)]">
            No regression alerts fired. Alerts trigger when a score drops more than 10% below the rolling baseline for the same (model, category).
          </div>
        ) : (
          <div className="space-y-2">
            {alerts.map((a) => (
              <div
                key={a.alert_id}
                className="p-3 rounded border border-amber-500/30 bg-amber-500/5 flex flex-wrap items-center justify-between gap-3 text-xs"
              >
                <div className="flex items-center gap-2.5">
                  <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                  <div>
                    <div className="font-mono font-semibold">
                      {a.model} <span className="text-[var(--text-muted)]">({a.category})</span>
                    </div>
                    <div className="text-[var(--text-muted)]">
                      Baseline {a.window_avg} → Current {a.current_val} · Fired{" "}
                      {new Date(a.fired_at).toLocaleString()}
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-2 font-mono">
                  <span className="px-2 py-0.5 rounded bg-amber-500/20 text-amber-400">
                    -{a.delta_pct}% ({a.severity})
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
