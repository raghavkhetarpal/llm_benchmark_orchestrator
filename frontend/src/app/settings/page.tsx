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
import type { ModelSpec, ProviderSpec } from "@/lib/types";

export default function SettingsPage() {
  const [providers, setProviders] = useState<ProviderSpec[]>([]);
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [judgeChain, setJudgeChain] = useState<string[]>([]);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const fetchRegistry = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [pRes, mRes] = await Promise.all([
        apiRequest<{ providers: ProviderSpec[] }>("/providers"),
        apiRequest<{ models: ModelSpec[]; judge_chain: string[] }>("/models"),
      ]);
      setProviders(pRes.data.providers || []);
      const freeOnly = (mRes.data.models || []).filter(
        (m) => m.free_tier && !m.requires_billing && m.selectable && m.credentials_configured
      );
      setModels(freeOnly);
      setJudgeChain(mRes.data.judge_chain || []);
      setMeta(mRes.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchRegistry();
  }, [fetchRegistry]);

  return (
    <div>
      <h1>Providers &amp; Selectable Free-Tier Models</h1>
      <div style={{ display: "flex", gap: "0.75rem", marginBottom: "0.75rem" }}>
        <button type="button" onClick={fetchRegistry} disabled={loading}>
          {loading ? "Loading..." : "Fetch"}
        </button>
        <button type="button" className="secondary outline" onClick={fetchRegistry} disabled={loading}>
          Reset
        </button>
      </div>

      <RequestMetaBar meta={meta} resultCount={models.length} />
      <ErrorBanner error={error} />

      <h2>Providers</h2>
      {providers.length === 0 ? (
        <p>No results returned.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th style={TABLE_CELL}>Provider</th>
              <th style={TABLE_CELL}>Free Tier</th>
              <th style={TABLE_CELL}>Credentials</th>
              <th style={TABLE_CELL}>Enabled</th>
              <th style={TABLE_CELL}>RPM Limit</th>
              <th style={TABLE_CELL}>TPM Limit</th>
            </tr>
          </thead>
          <tbody>
            {providers.map((p) => (
              <tr key={p.provider}>
                <td style={{ ...TABLE_CELL, ...MONO }}>{p.provider}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{String(p.free_tier)}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{String(p.credentials_configured)}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{String(p.enabled)}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{p.rpm_limit}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{p.tpm_limit ?? "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2 style={{ marginTop: "1rem" }}>Selectable Free-Tier Models</h2>
      <p style={MONO}>Judge Chain: {judgeChain.join(" -> ") || "none"}</p>
      {models.length === 0 ? (
        <p>No results returned.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th style={TABLE_CELL}>Model ID</th>
              <th style={TABLE_CELL}>Provider</th>
              <th style={TABLE_CELL}>Context Window</th>
              <th style={TABLE_CELL}>RPM</th>
              <th style={TABLE_CELL}>Judge Capable</th>
            </tr>
          </thead>
          <tbody>
            {models.map((m) => (
              <tr key={m.model_id}>
                <td style={{ ...TABLE_CELL, ...MONO }}>{m.model_id}</td>
                <td style={TABLE_CELL}>{m.provider}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{m.context_window}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{m.rpm_limit}</td>
                <td style={{ ...TABLE_CELL, ...MONO }}>{String(m.is_judge_capable)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <JsonResponseView data={{ providers, judge_chain: judgeChain, models }} />
    </div>
  );
}
