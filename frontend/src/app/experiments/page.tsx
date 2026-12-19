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
import type { DatasetSpec, ExperimentDetailResponse, ExperimentRecord, ModelSpec } from "@/lib/types";

export default function ExperimentsPage() {
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [datasets, setDatasets] = useState<DatasetSpec[]>([]);
  const [experiments, setExperiments] = useState<ExperimentRecord[]>([]);
  const [selectedDetail, setSelectedDetail] = useState<ExperimentDetailResponse | null>(null);

  const [name, setName] = useState("Free-tier core-eval run");
  const [description, setDescription] = useState("");
  const [datasetId, setDatasetId] = useState("core-eval-7");
  const [selectedModels, setSelectedModels] = useState<string[]>([]);
  const [priority, setPriority] = useState(6);
  const [temperature, setTemperature] = useState("0");
  const [maxTokens, setMaxTokens] = useState(128);

  const [loading, setLoading] = useState(false);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const loadInitial = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [mRes, dRes, eRes] = await Promise.all([
        apiRequest<{ models: ModelSpec[] }>("/models"),
        apiRequest<{ datasets: DatasetSpec[] }>("/datasets"),
        apiRequest<{ experiments: ExperimentRecord[] }>("/experiments?limit=20"),
      ]);
      const freeSelectable = (mRes.data.models || []).filter(
        (m) => m.free_tier && !m.requires_billing && m.selectable && m.credentials_configured
      );
      setModels(freeSelectable);
      setSelectedModels((prev) => (prev.length > 0 ? prev : freeSelectable.slice(0, 1).map((m) => m.model_id)));
      setDatasets(dRes.data.datasets || []);
      setExperiments(eRes.data.experiments || []);
      setMeta(eRes.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadInitial();
  }, [loadInitial]);

  const toggleModel = (id: string) => {
    setSelectedModels((prev) =>
      prev.includes(id) ? prev.filter((m) => m !== id) : prev.length < 6 ? [...prev, id] : prev
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || selectedModels.length === 0) return;
    setLoading(true);
    setError(null);
    try {
      const createRes = await apiRequest<{ experiment_id: string }>("/experiments", {
        method: "POST",
        body: JSON.stringify({
          name: name.trim(),
          description: description.trim(),
          dataset_id: datasetId,
          models: selectedModels,
          priority,
          temperature: temperature === "" ? null : Number(temperature),
          max_tokens: maxTokens,
        }),
      });
      setMeta(createRes.meta);
      const detailRes = await apiRequest<ExperimentDetailResponse>(
        `/experiments/${createRes.data.experiment_id}`
      );
      setSelectedDetail(detailRes.data);
      const listRes = await apiRequest<{ experiments: ExperimentRecord[] }>("/experiments?limit=20");
      setExperiments(listRes.data.experiments || []);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  };

  const handleReset = () => {
    setName("Free-tier core-eval run");
    setDescription("");
    setDatasetId("core-eval-7");
    setPriority(6);
    setTemperature("0");
    setMaxTokens(128);
    setSelectedDetail(null);
    setError(null);
    loadInitial();
  };

  const fetchDetail = async (id: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<ExperimentDetailResponse>(`/experiments/${id}`);
      setSelectedDetail(res.data);
      setMeta(res.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div>
      <h1>Experiments (POST /experiments)</h1>
      <form onSubmit={handleSubmit}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "0.75rem" }}>
          <label>
            Name
            <input type="text" value={name} onChange={(e) => setName(e.target.value)} required disabled={loading} />
          </label>
          <label>
            Dataset
            <select value={datasetId} onChange={(e) => setDatasetId(e.target.value)} disabled={loading}>
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.id} ({d.item_count} prompts)
                </option>
              ))}
            </select>
          </label>
        </div>

        <label>
          Description
          <input type="text" value={description} onChange={(e) => setDescription(e.target.value)} disabled={loading} />
        </label>

        <fieldset>
          <legend>Selectable Free-Tier Models</legend>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: "0.35rem" }}>
            {models.map((m) => (
              <label key={m.model_id} style={{ display: "flex", alignItems: "center", gap: "0.4rem", margin: 0 }}>
                <input
                  type="checkbox"
                  checked={selectedModels.includes(m.model_id)}
                  onChange={() => toggleModel(m.model_id)}
                  disabled={loading}
                />
                <span style={MONO}>{m.model_id}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: "0.75rem" }}>
          <label>
            Priority (1-10)
            <input type="number" min={1} max={10} value={priority} onChange={(e) => setPriority(Number(e.target.value))} disabled={loading} />
          </label>
          <label>
            Temperature (0-2)
            <input type="number" min={0} max={2} step={0.1} value={temperature} onChange={(e) => setTemperature(e.target.value)} disabled={loading} />
          </label>
          <label>
            Max Tokens (32-2048)
            <input type="number" min={32} max={2048} value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} disabled={loading} />
          </label>
        </div>

        <div style={{ display: "flex", gap: "0.75rem" }}>
          <button type="submit" disabled={loading || selectedModels.length === 0}>
            {loading ? "Loading..." : "Submit"}
          </button>
          <button type="button" className="secondary outline" onClick={handleReset} disabled={loading}>
            Reset
          </button>
        </div>
      </form>

      <RequestMetaBar meta={meta} resultCount={experiments.length} />
      <ErrorBanner error={error} />

      <h2>Experiment History</h2>
      {experiments.length === 0 ? (
        <p>No results returned.</p>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th style={TABLE_CELL}>ID</th>
                <th style={TABLE_CELL}>Name</th>
                <th style={TABLE_CELL}>Dataset</th>
                <th style={TABLE_CELL}>Status</th>
                <th style={TABLE_CELL}>Prompts</th>
                <th style={TABLE_CELL}>Created</th>
                <th style={TABLE_CELL}>Action</th>
              </tr>
            </thead>
            <tbody>
              {experiments.map((exp) => (
                <tr key={exp.experiment_id}>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{exp.experiment_id.slice(0, 8)}</td>
                  <td style={TABLE_CELL}>{exp.name}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{exp.dataset_name}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{exp.status}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{exp.total_prompts}</td>
                  <td style={{ ...TABLE_CELL, ...MONO }}>{exp.created_at}</td>
                  <td style={TABLE_CELL}>
                    <button type="button" className="secondary outline" onClick={() => fetchDetail(exp.experiment_id)} disabled={loading}>
                      Fetch
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {selectedDetail && (
        <section style={{ marginTop: "1rem" }}>
          <h3>Experiment Detail</h3>
          <KeyValueList
            items={[
              { label: "experiment_id", value: selectedDetail.experiment.experiment_id, mono: true },
              { label: "name", value: selectedDetail.experiment.name },
              { label: "dataset_name", value: selectedDetail.experiment.dataset_name, mono: true },
              { label: "jobs_count", value: selectedDetail.jobs.length, mono: true },
            ]}
          />
          <JsonResponseView data={selectedDetail} />
        </section>
      )}
    </div>
  );
}
