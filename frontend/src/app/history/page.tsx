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
import type { JobStatusResponse } from "@/lib/types";

interface HistoryJobRow {
  job_id: string;
  prompt: string;
  models: string[];
  status: string;
  category: string;
  avg_score?: number | null;
  created_at: string;
}

export default function HistoryPage() {
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [limit, setLimit] = useState(25);
  const [jobs, setJobs] = useState<HistoryJobRow[]>([]);
  const [selectedJob, setSelectedJob] = useState<JobStatusResponse | null>(null);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchHistory = useCallback(async (q: string, st: string, lim: number) => {
    setLoading(true);
    setError(null);
    try {
      const qs = new URLSearchParams({ limit: String(lim) });
      if (q.trim()) qs.set("search", q.trim());
      if (st.trim()) qs.set("status", st.trim());
      const res = await apiRequest<{ jobs: HistoryJobRow[] }>(`/benchmark/history?${qs.toString()}`);
      setJobs(res.data.jobs || []);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchHistory("", "", 25);
  }, [fetchHistory]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    fetchHistory(search, statusFilter, limit);
  };

  const handleReset = () => {
    setSearch("");
    setStatusFilter("");
    setLimit(25);
    setSelectedJob(null);
    fetchHistory("", "", 25);
  };

  const fetchJobDetail = async (jobId: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<JobStatusResponse>(`/benchmark/${jobId}`);
      setSelectedJob(res.data);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <h1>History (GET /benchmark/history)</h1>
      <form onSubmit={handleSubmit} style={{ display: "flex", gap: "0.75rem", alignItems: "end", flexWrap: "wrap" }}>
        <label style={{ margin: 0 }}>
          Search Prompt
          <input type="text" value={search} onChange={(e) => setSearch(e.target.value)} disabled={loading} />
        </label>
        <label style={{ margin: 0 }}>
          Status
          <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} disabled={loading}>
            <option value="">all</option>
            <option value="done">done</option>
            <option value="queued">queued</option>
            <option value="running">running</option>
            <option value="failed">failed</option>
            <option value="completed_with_errors">completed_with_errors</option>
          </select>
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

      <RequestMetaBar meta={meta} resultCount={jobs.length} />
      <ErrorBanner error={error} />

      {loading && jobs.length === 0 ? (
        <p>Loading...</p>
      ) : jobs.length === 0 ? (
        <p>No results returned.</p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={TABLE_CELL}>Job ID</th>
                <th style={TABLE_CELL}>Status</th>
                <th style={TABLE_CELL}>Category</th>
                <th style={TABLE_CELL}>Models</th>
                <th style={TABLE_CELL}>Avg Score</th>
                <th style={TABLE_CELL}>Created</th>
                <th style={TABLE_CELL}>Action</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.job_id}>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{j.job_id.slice(0, 8)}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{j.status}</td>
                  <td style={TABLE_CELL}>{j.category}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{(j.models || []).join(", ")}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{j.avg_score ?? "-"}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{j.created_at}</td>
                  <td style={TABLE_CELL}>
                    <button type="button" className="secondary outline" onClick={() => fetchJobDetail(j.job_id)} disabled={loading}>
                      Fetch
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedJob && (
        <section style={{ marginTop: "1rem" }}>
          <h2>Job Detail</h2>
          <KeyValueList
            items={[
              { label: "job_id", value: selectedJob.job_id, mono: true },
              { label: "status", value: selectedJob.status, mono: true },
              { label: "prompt", value: selectedJob.prompt },
              { label: "winner", value: selectedJob.winner ?? "null", mono: true },
              { label: "fastest_model", value: selectedJob.fastest_model ?? "null", mono: true },
            ]}
          />
          <JsonResponseView data={selectedJob} />
        </section>
      )}
    </div>
  );
}
