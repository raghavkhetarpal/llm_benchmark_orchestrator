"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Cpu,
  Layers,
  Sparkles,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type {
  AlertItem,
  ExperimentRecord,
  LeaderboardEntry,
  OverviewStats,
  ProviderSpec,
} from "@/lib/types";

export default function OverviewPage() {
  const { demoMode, setDemoMode } = useAppContext();
  const [overview, setOverview] = useState<OverviewStats | null>(null);
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [experiments, setExperiments] = useState<ExperimentRecord[]>([]);
  const [providers, setProviders] = useState<ProviderSpec[]>([]);
  const [queueDepth, setQueueDepth] = useState<number>(0);
  const [activeWorkers, setActiveWorkers] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError(null);
      try {
        if (demoMode) {
          const [ov, lb, al, ex, prov] = await Promise.all([
            apiFetch<OverviewStats>("/demo/overview"),
            apiFetch<{ leaderboard: LeaderboardEntry[] }>("/demo/leaderboard"),
            apiFetch<{ alerts: AlertItem[] }>("/demo/alerts"),
            apiFetch<{ experiments: ExperimentRecord[] }>("/demo/experiments"),
            apiFetch<{ providers: ProviderSpec[] }>("/providers"),
          ]);
          if (!active) return;
          setOverview(ov);
          setLeaderboard(lb.leaderboard);
          setAlerts(al.alerts);
          setExperiments(ex.experiments);
          setProviders(prov.providers);
          setQueueDepth(0);
          setActiveWorkers(0);
        } else {
          const [ov, lb, al, ex, q, prov] = await Promise.all([
            apiFetch<OverviewStats>("/metrics/overview"),
            apiFetch<{ leaderboard: LeaderboardEntry[] }>("/metrics/leaderboard?window=7d"),
            apiFetch<{ alerts: AlertItem[] }>("/alerts?limit=5"),
            apiFetch<{ experiments: ExperimentRecord[] }>("/experiments?limit=5"),
            apiFetch<{
              queue_depth: number;
              worker_utilization: Record<string, { active: number }>;
            }>("/metrics/queue"),
            apiFetch<{ providers: ProviderSpec[] }>("/providers"),
          ]);
          if (!active) return;
          setOverview(ov);
          setLeaderboard(lb.leaderboard);
          setAlerts(al.alerts);
          setExperiments(ex.experiments);
          setProviders(prov.providers);
          setQueueDepth(q.queue_depth);
          setActiveWorkers(
            Object.values(q.worker_utilization || {}).reduce((acc, w) => acc + w.active, 0)
          );
        }
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : "Failed to load overview");
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => {
      active = false;
    };
  }, [demoMode]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Platform Overview</h1>
          <p className="text-sm text-[var(--text-muted)]">
            LLM evaluation metrics, infrastructure utilization, and provider readiness.
          </p>
        </div>
        <Link
          href="/playground"
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-md text-sm font-medium bg-[var(--accent)] text-white hover:opacity-90"
        >
          <span>Open Playground</span>
          <ArrowRight className="h-4 w-4" />
        </Link>
      </div>

      {error && (
        <div className="p-3 rounded-md border border-red-500/40 bg-red-500/10 text-red-400 text-sm">
          {error}
        </div>
      )}

      {/* 30-Second Onboarding Strip */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] grid grid-cols-1 lg:grid-cols-4 gap-4 items-center">
        <div className="lg:col-span-2 space-y-1">
          <div className="text-xs font-semibold uppercase tracking-wider text-[var(--accent)]">
            How ModelBench Works
          </div>
          <p className="text-xs text-[var(--text-muted)] leading-relaxed">
            Submit a prompt or batch dataset → jobs route through priority-laned Redis Streams to concurrent Groq, Gemini, and OpenRouter workers → an isolated LLM-as-a-judge rubric scores responses across 5 dimensions → TimescaleDB &amp; WebSockets track latency and quality regressions.
          </p>
        </div>
        <div className="lg:col-span-2 flex flex-wrap lg:justify-end gap-2">
          <Link
            href="/playground"
            className="px-3 py-1.5 rounded-md text-xs font-medium bg-[var(--accent)] text-white hover:opacity-90"
          >
            1. Launch Playground
          </Link>
          <Link
            href="/monitor"
            className="px-3 py-1.5 rounded-md text-xs border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
          >
            2. Watch Live Workers
          </Link>
          {!demoMode && (
            <button
              onClick={() => setDemoMode(true)}
              className="px-3 py-1.5 rounded-md text-xs border border-amber-500/40 text-amber-400 hover:bg-amber-500/10"
            >
              Try Demo Mode
            </button>
          )}
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <KpiCard
          label="Benchmark Jobs"
          value={loading ? "—" : String(overview?.total_jobs ?? 0)}
          sub={`${overview?.done_jobs ?? 0} completed`}
          icon={<Layers className="h-4 w-4 text-[var(--accent)]" />}
        />
        <KpiCard
          label="Model Evaluations"
          value={loading ? "—" : String(overview?.total_evaluations ?? 0)}
          sub={`${overview?.success_rate_pct ?? 0}% success (${overview?.failed_evaluations ?? 0} failed)`}
          icon={<CheckCircle2 className="h-4 w-4 text-emerald-400" />}
        />
        <KpiCard
          label="Avg Quality Score"
          value={
            loading
              ? "—"
              : overview?.avg_quality_score !== null && overview?.avg_quality_score !== undefined
              ? `${overview.avg_quality_score} / 10`
              : "No scores yet"
          }
          sub="5-dimension LLM judge"
          icon={<Sparkles className="h-4 w-4 text-amber-400" />}
        />
        <KpiCard
          label="Median Latency (p50)"
          value={
            loading
              ? "—"
              : overview?.p50_latency_ms != null
              ? `${overview.p50_latency_ms} ms`
              : "—"
          }
          sub={`p95: ${overview?.p95_latency_ms ?? "—"} ms · p99: ${overview?.p99_latency_ms ?? "—"} ms`}
          icon={<Clock className="h-4 w-4 text-cyan-400" />}
        />
      </div>

      {/* Infra Strip */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] flex items-center justify-between">
          <div>
            <div className="text-xs text-[var(--text-muted)]">Queue Depth</div>
            <div className="text-lg font-mono font-semibold">{queueDepth}</div>
          </div>
          <Activity className="h-5 w-5 text-[var(--text-muted)]" />
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] flex items-center justify-between">
          <div>
            <div className="text-xs text-[var(--text-muted)]">Active Workers</div>
            <div className="text-lg font-mono font-semibold">{activeWorkers}</div>
          </div>
          <Cpu className="h-5 w-5 text-[var(--text-muted)]" />
        </div>
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="text-xs text-[var(--text-muted)] mb-2">Provider Availability</div>
          <div className="flex flex-wrap gap-1.5">
            {providers.map((p) => (
              <span
                key={p.provider}
                className={`px-2 py-0.5 rounded text-xs font-mono border ${
                  p.enabled && p.credentials_configured
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-400"
                    : "border-[var(--border)] text-[var(--text-muted)]"
                }`}
              >
                {p.display_name}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Activity + Leaderboard */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <h2 className="text-sm font-medium mb-1">Evaluation Activity (24h)</h2>
          <p className="text-xs text-[var(--text-muted)] mb-3">
            Hourly model evaluation volume and successful completions.
          </p>
          {overview?.activity_series && overview.activity_series.length > 0 ? (
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={overview.activity_series}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
                  <XAxis
                    dataKey="bucket"
                    tickFormatter={(v) => new Date(v).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                    tick={{ fill: "#a1a1aa", fontSize: 11 }}
                  />
                  <YAxis tick={{ fill: "#a1a1aa", fontSize: 11 }} />
                  <Tooltip />
                  <Area type="monotone" dataKey="evaluations" stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.2} />
                  <Area type="monotone" dataKey="successes" stroke="#10b981" fill="#10b981" fillOpacity={0.15} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="h-60 flex items-center justify-center text-sm text-[var(--text-muted)]">
              No evaluation activity in the last 24 hours. Run a prompt in Playground or enable Demo Mode.
            </div>
          )}
        </div>

        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-medium">Top Models (7d)</h2>
            <Link href="/leaderboard" className="text-xs text-[var(--accent)] hover:underline">
              Full leaderboard
            </Link>
          </div>
          {leaderboard.length > 0 ? (
            <div className="space-y-2.5">
              {leaderboard.slice(0, 5).map((entry) => (
                <div
                  key={entry.model}
                  className="p-2.5 rounded border border-[var(--border)] bg-[var(--surface-elevated)] flex items-center justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-mono truncate">{entry.model}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      {entry.evaluations} evals · p50 {entry.p50_latency_ms ?? "—"} ms
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="text-sm font-mono font-semibold">
                      {entry.avg_score !== null ? entry.avg_score.toFixed(1) : "—"}
                    </div>
                    <div className="text-[11px] text-emerald-400 font-mono">
                      {entry.win_rate_pct}% win
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-sm text-[var(--text-muted)] py-8 text-center">
              No leaderboard data yet.
            </div>
          )}
        </div>
      </div>

      {/* Recent Experiments + Alerts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-medium">Recent Experiments</h2>
            <Link href="/experiments" className="text-xs text-[var(--accent)] hover:underline">
              View all
            </Link>
          </div>
          {experiments.length > 0 ? (
            <div className="space-y-2">
              {experiments.map((e) => (
                <div key={e.experiment_id} className="p-2.5 rounded border border-[var(--border)] flex items-center justify-between text-xs">
                  <div>
                    <div className="font-medium">{e.name}</div>
                    <div className="text-[var(--text-muted)]">
                      {e.total_prompts} prompts · {e.models.length} models
                    </div>
                  </div>
                  <span className="px-2 py-0.5 rounded font-mono border border-[var(--border)]">
                    {e.status}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-sm text-[var(--text-muted)] py-6 text-center">No experiments run yet.</div>
          )}
        </div>

        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-medium">Recent Regression Alerts</h2>
            <Link href="/alerts" className="text-xs text-[var(--accent)] hover:underline">
              View all
            </Link>
          </div>
          {alerts.length > 0 ? (
            <div className="space-y-2">
              {alerts.map((a) => (
                <div key={a.alert_id} className="p-2.5 rounded border border-amber-500/30 bg-amber-500/5 flex items-center justify-between text-xs">
                  <div className="flex items-center gap-2">
                    <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
                    <div>
                      <div className="font-mono">{a.model}</div>
                      <div className="text-[var(--text-muted)]">
                        {a.category} · avg {a.window_avg} → {a.current_val}
                      </div>
                    </div>
                  </div>
                  <span className="font-mono text-amber-400">-{a.delta_pct}%</span>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-sm text-[var(--text-muted)] py-6 text-center">No quality regressions detected.</div>
          )}
        </div>
      </div>
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  icon,
}: {
  label: string;
  value: string;
  sub: string;
  icon: React.ReactNode;
}) {
  return (
    <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs text-[var(--text-muted)]">{label}</span>
        {icon}
      </div>
      <div className="text-xl font-mono font-semibold tracking-tight">{value}</div>
      <div className="text-xs text-[var(--text-muted)] mt-1">{sub}</div>
    </div>
  );
}
