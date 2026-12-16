"use client";

import React, { useEffect, useState } from "react";
import { Download, Eye, Search, Trash2 } from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import type { JobStatusResponse } from "@/lib/types";

interface HistoryItem {
  job_id: string;
  prompt: string;
  models: string[];
  priority: number;
  status: string;
  category: string;
  created_at: string;
  completed_at?: string | null;
  completed_models?: number;
  avg_score?: number | null;
}

export default function HistoryPage() {
  const { demoMode } = useAppContext();
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [page, setPage] = useState(0);
  const [selectedJob, setSelectedJob] = useState<JobStatusResponse | null>(null);
  const limit = 15;

  const load = async () => {
    if (demoMode) {
      const res = await apiFetch<{ jobs: JobStatusResponse[] }>("/demo/jobs");
      setItems(
        res.jobs.map((j) => ({
          job_id: j.job_id,
          prompt: j.prompt,
          models: j.results.map((r) => r.model),
          priority: 1,
          status: j.status,
          category: j.category,
          created_at: j.created_at,
          completed_at: j.completed_at,
        }))
      );
      setTotal(res.jobs.length);
      return;
    }
    const params = new URLSearchParams({ limit: String(limit), offset: String(page * limit) });
    if (search.trim()) params.set("search", search.trim());
    if (statusFilter) params.set("status", statusFilter);
    const res = await apiFetch<{ total: number; jobs: HistoryItem[] }>(
      `/benchmark/history?${params.toString()}`
    );
    setItems(res.jobs);
    setTotal(res.total);
  };

  useEffect(() => {
    load().catch(() => {});
  }, [demoMode, page, statusFilter]);

  const inspect = async (jobId: string) => {
    if (demoMode) {
      const res = await apiFetch<{ jobs: JobStatusResponse[] }>("/demo/jobs");
      const found = res.jobs.find((j) => j.job_id === jobId) || null;
      setSelectedJob(found);
      return;
    }
    const detail = await apiFetch<JobStatusResponse>(`/benchmark/${jobId}`);
    setSelectedJob(detail);
  };

  const handleDelete = async (jobId: string) => {
    if (demoMode) return;
    await apiFetch(`/benchmark/${jobId}`, { method: "DELETE" });
    if (selectedJob?.job_id === jobId) setSelectedJob(null);
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Benchmark History</h1>
        <p className="text-sm text-[var(--text-muted)]">
          Search, filter, inspect, export, and manage persisted benchmark runs.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="h-4 w-4 absolute left-3 top-2.5 text-[var(--text-muted)]" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                setPage(0);
                load();
              }
            }}
            placeholder="Search prompts (press Enter)..."
            className="w-full rounded border border-[var(--border)] bg-[var(--surface)] pl-9 pr-3 py-2 text-xs"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setPage(0);
            setStatusFilter(e.target.value);
          }}
          className="rounded border border-[var(--border)] bg-[var(--surface)] px-3 py-2 text-xs"
        >
          <option value="">All Statuses</option>
          <option value="done">done</option>
          <option value="completed_with_errors">completed_with_errors</option>
          <option value="running">running</option>
          <option value="queued">queued</option>
          <option value="failed">failed</option>
        </select>
        <button
          onClick={() => {
            setPage(0);
            load();
          }}
          className="px-3 py-2 rounded border border-[var(--border)] text-xs hover:bg-[var(--surface-elevated)]"
        >
          Search
        </button>
      </div>

      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] overflow-x-auto">
        {items.length === 0 ? (
          <div className="py-10 text-center text-sm text-[var(--text-muted)]">No benchmark records found.</div>
        ) : (
          <table className="w-full text-xs text-left border-collapse">
            <thead>
              <tr className="border-b border-[var(--border)] text-[var(--text-muted)]">
                <th className="py-2 pr-3">Prompt</th>
                <th className="py-2 px-2">Category</th>
                <th className="py-2 px-2">Models</th>
                <th className="py-2 px-2">Status</th>
                <th className="py-2 px-2">Avg Score</th>
                <th className="py-2 px-2">Created</th>
                <th className="py-2 pl-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => (
                <tr key={row.job_id} className="border-b border-[var(--border)]/50">
                  <td className="py-2.5 pr-3 max-w-xs truncate">{row.prompt}</td>
                  <td className="py-2.5 px-2 font-mono text-[var(--text-muted)]">{row.category}</td>
                  <td className="py-2.5 px-2 font-mono">{row.models?.length ?? 0}</td>
                  <td className="py-2.5 px-2 font-mono">{row.status}</td>
                  <td className="py-2.5 px-2 font-mono">{row.avg_score ?? "—"}</td>
                  <td className="py-2.5 px-2 text-[var(--text-muted)]">
                    {new Date(row.created_at).toLocaleString()}
                  </td>
                  <td className="py-2.5 pl-2 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        onClick={() => inspect(row.job_id)}
                        className="p-1.5 rounded border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
                        title="Inspect"
                      >
                        <Eye className="h-3.5 w-3.5" />
                      </button>
                      {!demoMode && (
                        <>
                          <a
                            href={`${API_BASE}/benchmark/${row.job_id}/export?format=csv`}
                            target="_blank"
                            rel="noreferrer"
                            className="p-1.5 rounded border border-[var(--border)] hover:bg-[var(--surface-elevated)]"
                            title="Export CSV"
                          >
                            <Download className="h-3.5 w-3.5" />
                          </a>
                          <button
                            onClick={() => handleDelete(row.job_id)}
                            className="p-1.5 rounded border border-[var(--border)] hover:bg-red-500/10 text-red-400"
                            title="Delete"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {total > limit && (
          <div className="flex items-center justify-between pt-3 text-xs text-[var(--text-muted)]">
            <span>
              Showing {page * limit + 1}–{Math.min((page + 1) * limit, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="px-2.5 py-1 rounded border border-[var(--border)] disabled:opacity-40"
              >
                Previous
              </button>
              <button
                disabled={(page + 1) * limit >= total}
                onClick={() => setPage((p) => p + 1)}
                className="px-2.5 py-1 rounded border border-[var(--border)] disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>

      {selectedJob && (
        <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold font-mono">Job {selectedJob.job_id}</h2>
            <button onClick={() => setSelectedJob(null)} className="text-xs text-[var(--text-muted)] hover:underline">
              Close
            </button>
          </div>
          <p className="text-xs text-[var(--text-muted)]">{selectedJob.prompt}</p>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {selectedJob.results.map((r) => (
              <div key={r.model} className="p-3 rounded border border-[var(--border)] bg-[var(--bg)] space-y-1 text-xs">
                <div className="flex justify-between font-mono font-semibold">
                  <span>{r.model}</span>
                  <span>Score: {r.scores?.total ?? "—"} · {r.latency_ms ?? "—"}ms</span>
                </div>
                <pre className="whitespace-pre-wrap font-sans max-h-40 overflow-y-auto text-[var(--text-muted)]">
                  {r.response}
                </pre>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
