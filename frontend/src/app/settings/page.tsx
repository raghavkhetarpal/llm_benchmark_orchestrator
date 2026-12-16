"use client";

import React, { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { ModelSpec, ProviderSpec } from "@/lib/types";

export default function SettingsPage() {
  const { demoMode, setDemoMode, theme, toggleTheme } = useAppContext();
  const [providers, setProviders] = useState<ProviderSpec[]>([]);
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [judgeChain, setJudgeChain] = useState<string[]>([]);

  useEffect(() => {
    apiFetch<{ providers: ProviderSpec[] }>("/providers")
      .then((r) => setProviders(r.providers))
      .catch(() => {});
    apiFetch<{ models: ModelSpec[]; judge_chain: string[] }>("/models?include_disabled=true")
      .then((r) => {
        setModels(r.models);
        setJudgeChain(r.judge_chain);
      })
      .catch(() => {});
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Settings & Registry</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Provider configuration status, centralized model registry, rate-limit budgets, and workspace preferences. Server API keys are never sent to the browser.
        </p>
      </div>

      {/* Preferences */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] flex items-center justify-between">
          <div>
            <div className="text-sm font-medium">Execution Mode</div>
            <div className="text-xs text-[var(--text-muted)]">
              Demo Mode displays isolated recorded/simulated fixtures without calling external LLM APIs.
            </div>
          </div>
          <button
            onClick={() => setDemoMode(!demoMode)}
            className={`px-3 py-1.5 rounded text-xs font-mono border ${
              demoMode ? "border-amber-500/40 text-amber-400" : "border-emerald-500/40 text-emerald-400"
            }`}
          >
            {demoMode ? "DEMO MODE" : "LIVE MODE"}
          </button>
        </div>

        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] flex items-center justify-between">
          <div>
            <div className="text-sm font-medium">Color Theme</div>
            <div className="text-xs text-[var(--text-muted)]">Switch between dark and light interface themes.</div>
          </div>
          <button
            onClick={toggleTheme}
            className="px-3 py-1.5 rounded text-xs font-mono border border-[var(--border)]"
          >
            {theme.toUpperCase()}
          </button>
        </div>
      </div>

      {/* Providers */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
        <h2 className="text-sm font-medium">Configured Providers</h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {providers.map((p) => (
            <div key={p.provider} className="p-3 rounded border border-[var(--border)] bg-[var(--surface-elevated)] space-y-1 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold">{p.display_name}</span>
                <span
                  className={`px-2 py-0.5 rounded font-mono border ${
                    p.credentials_configured
                      ? "border-emerald-500/30 text-emerald-400"
                      : "border-red-500/30 text-red-400"
                  }`}
                >
                  {p.credentials_configured ? "Key Configured" : "Key Missing"}
                </span>
              </div>
              <div className="font-mono text-[11px] text-[var(--text-muted)]">
                Env: {p.credential_env_var} · {p.free_tier ? "Free Tier" : "Paid BYOK"} ·{" "}
                {p.enabled ? "Enabled" : "Disabled"}
              </div>
              <div className="text-[11px] text-[var(--text-muted)]">{p.notes}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Model Registry */}
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3 overflow-x-auto">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-medium">Centralized Model Registry</h2>
          <span className="text-xs font-mono text-[var(--text-muted)]">
            Judge Chain: {judgeChain.join(" → ")}
          </span>
        </div>
        <table className="w-full text-xs text-left border-collapse">
          <thead>
            <tr className="border-b border-[var(--border)] text-[var(--text-muted)]">
              <th className="py-2 pr-3">Model ID</th>
              <th className="py-2 px-2">Provider</th>
              <th className="py-2 px-2">Free Tier</th>
              <th className="py-2 px-2">Context</th>
              <th className="py-2 px-2">Concurrency</th>
              <th className="py-2 px-2">RPM / RPD</th>
              <th className="py-2 pl-2">Status</th>
            </tr>
          </thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.model_id} className="border-b border-[var(--border)]/50 font-mono">
                <td className="py-2 pr-3">{m.model_id}</td>
                <td className="py-2 px-2 capitalize">{m.provider}</td>
                <td className="py-2 px-2">{m.free_tier ? "Yes" : "Paid"}</td>
                <td className="py-2 px-2">{Math.round(m.context_window / 1024)}K</td>
                <td className="py-2 px-2">{m.concurrency}</td>
                <td className="py-2 px-2">
                  {m.rpm_limit} / {m.rpd_limit ?? "∞"}
                </td>
                <td className="py-2 pl-2">{m.selectable ? "selectable" : m.availability}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
