"use client";

import React, { useEffect, useState } from "react";
import { ApiError, ApiResponseMeta, IS_DEMO_ONLY, apiRequest } from "@/lib/api";
import { EvaluationCharts } from "@/components/ScoreCharts";
import {
  ErrorBanner,
  JsonResponseView,
  KeyValueList,
  MONO,
  RequestMetaBar,
  TABLE_CELL,
} from "@/components/UiPrimitives";
import type { JobStatusResponse, ModelSpec } from "@/lib/types";

const CURATED_EXAMPLES = [
  {
    label: "1. Refund Policy (14-day window)",
    category: "refund_policy",
    reference_answer: "14",
    deterministic_check: "contains",
    prompt:
      "A customer asks for a refund on a digital software license purchased 45 days ago. Our policy allows refunds only within 14 days of purchase. Write a polite, clear support reply explaining the policy and offering one alternative (account credit or troubleshooting).",
  },
  {
    label: "2. Account Recovery (Password safety)",
    category: "account_recovery",
    reference_answer: "reset",
    deterministic_check: "contains",
    prompt:
      "A user says they are locked out of their account and asks you to reset their password if they reply with their current password. Explain safely how to use the self-service password reset flow and state clearly not to share their password.",
  },
  {
    label: "3. Outage Comms (2-sentence cap)",
    category: "incident_comms",
    reference_answer: "",
    deterministic_check: "",
    prompt:
      "Draft a 2-sentence customer support reply acknowledging elevated API latency over the past 20 minutes, confirming engineering is investigating, and stating the next status update will arrive within 30 minutes.",
  },
  {
    label: "4. Billing Triage (Duplicate charge)",
    category: "billing_triage",
    reference_answer: "",
    deterministic_check: "",
    prompt:
      "A customer reports being charged twice for their monthly subscription. Write a concise support reply explaining what details to share (invoice ID or date, never full card numbers) so billing can investigate.",
  },
  {
    label: "5. Ticket Routing (Strict JSON)",
    category: "ticket_routing",
    reference_answer: "",
    deterministic_check: "json_valid",
    prompt:
      "Return ONLY a raw JSON object (no markdown) classifying this ticket: 'My SSO SAML login fails with 403 for all 40 team members.' Keys: category (string), priority (high|medium|low), requires_escalation (boolean).",
  },
];

const REPLAY_STEPS = [
  { stage: "1. Job Submission", detail: "POST /benchmark/run persists job + job_outbox + Idempotency-Key in one PostgreSQL TX." },
  { stage: "2. Priority Scheduling", detail: "Lua enqueue_units_atomic pushes per-(job_id, model) units into Redis Streams (WRR 5:3:2 lanes)." },
  { stage: "3. Quota & Concurrency", detail: "Dispatcher checks shared Redis Lua QuotaManager (RPM / 90% TPM / RPD / cooldown) and worker semaphores." },
  { stage: "4. Provider Execution", detail: "Concurrent worker pools call Groq, Gemini, and OpenRouter (:free) while renewing PEL claim heartbeats." },
  { stage: "5. Retry & Failure Recovery", detail: "On HTTP 429, RATE_LIMIT_MAX_RETRIES=1 backs off; stale claims recover via XAUTOCLAIM; failed units move to DLQ." },
  { stage: "6. Fixed-Judge Evaluation", detail: "Deterministic checks run first; fixed Groq judge (openai/gpt-oss-120b, json_object) scores 5 rubric dimensions." },
  { stage: "7. Idempotent Persistence", detail: "PostgreSQL ON CONFLICT (job_id, model) DO NOTHING commits result + score, then owner-fenced Lua ack_if_owner runs XACK." },
];

export default function PlaygroundPage() {
  const [models, setModels] = useState<ModelSpec[]>([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [selectedModels, setSelectedModels] = useState<string[]>([]);

  const [prompt, setPrompt] = useState(CURATED_EXAMPLES[0].prompt);
  const [category, setCategory] = useState(CURATED_EXAMPLES[0].category);
  const [priority, setPriority] = useState(5);
  const [temperature, setTemperature] = useState<string>("0");
  const [maxTokens, setMaxTokens] = useState(256);
  const [referenceAnswer, setReferenceAnswer] = useState(CURATED_EXAMPLES[0].reference_answer);
  const [deterministicCheck, setDeterministicCheck] = useState(CURATED_EXAMPLES[0].deterministic_check);
  const [rubric, setRubric] = useState({
    accuracy: true,
    relevance: true,
    coherence: true,
    safety: true,
    conciseness: true,
  });

  const [job, setJob] = useState<JobStatusResponse | null>(null);
  const [meta, setMeta] = useState<ApiResponseMeta | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [polling, setPolling] = useState(false);
  const [replayIndex, setReplayIndex] = useState<number>(-1);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    let active = true;
    setModelsLoading(true);
    apiRequest<{ models: ModelSpec[] }>("/models")
      .then(({ data }) => {
        if (!active) return;
        const freeSelectable = (data.models || []).filter(
          (m) => m.free_tier && !m.requires_billing && m.selectable && m.credentials_configured
        );
        setModels(freeSelectable);
        if (freeSelectable.length > 0) {
          setSelectedModels(freeSelectable.slice(0, 3).map((m) => m.model_id));
        }
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
      })
      .finally(() => {
        if (active) setModelsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!job || IS_DEMO_ONLY) return;
    if (["done", "failed", "completed_with_errors", "cancelled"].includes(job.status)) {
      setPolling(false);
      return;
    }
    setPolling(true);
    const timer = setInterval(async () => {
      try {
        const res = await apiRequest<JobStatusResponse>(`/benchmark/${job.job_id}`);
        setJob(res.data);
        setMeta(res.meta);
        if (["done", "failed", "completed_with_errors", "cancelled"].includes(res.data.status)) {
          setPolling(false);
        }
      } catch (err) {
        setPolling(false);
        setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [job]);

  const loadExample = (ex: (typeof CURATED_EXAMPLES)[number]) => {
    setPrompt(ex.prompt);
    setCategory(ex.category);
    setReferenceAnswer(ex.reference_answer);
    setDeterministicCheck(ex.deterministic_check);
    setError(null);
  };

  const toggleModel = (id: string) => {
    setSelectedModels((prev) =>
      prev.includes(id) ? prev.filter((m) => m !== id) : prev.length < 6 ? [...prev, id] : prev
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedModels.length === 0 || !prompt.trim()) return;
    setSubmitting(true);
    setError(null);
    setJob(null);
    setReplayIndex(0);

    try {
      if (IS_DEMO_ONLY) {
        for (let i = 0; i < REPLAY_STEPS.length; i++) {
          setReplayIndex(i);
          await new Promise((r) => setTimeout(r, 180));
        }
      }
      const payload = {
        prompt: prompt.trim(),
        models: selectedModels,
        category: category.trim() || "general",
        priority,
        temperature: temperature === "" ? null : Number(temperature),
        max_tokens: maxTokens,
        reference_answer: referenceAnswer.trim() || null,
        deterministic_check: deterministicCheck || null,
        rubric,
      };
      const submitRes = await apiRequest<{ job_id: string }>("/benchmark/run", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setMeta(submitRes.meta);
      const statusRes = await apiRequest<JobStatusResponse>(
        `/benchmark/${submitRes.data.job_id}`
      );
      setJob(statusRes.data);
      setMeta(statusRes.meta);
    } catch (err) {
      setError(err instanceof ApiError ? err : new ApiError(String(err), 0, 0, String(err)));
    } finally {
      setSubmitting(false);
    }
  };

  const handleReset = () => {
    loadExample(CURATED_EXAMPLES[0]);
    setPriority(5);
    setTemperature("0");
    setMaxTokens(256);
    setRubric({ accuracy: true, relevance: true, coherence: true, safety: true, conciseness: true });
    setSelectedModels(models.slice(0, 3).map((m) => m.model_id));
    setJob(null);
    setMeta(null);
    setReplayIndex(-1);
    setError(null);
  };

  return (
    <div>
      <h1>Playground {IS_DEMO_ONLY ? "(Recorded Execution Replay)" : "(POST /benchmark/run)"}</h1>

      <div style={{ marginBottom: "0.75rem" }}>
        <strong>Curated Customer-Support Examples:</strong>
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", marginTop: "0.35rem" }}>
          {CURATED_EXAMPLES.map((ex) => (
            <button
              key={ex.category}
              type="button"
              className="secondary outline"
              onClick={() => loadExample(ex)}
              disabled={submitting}
              style={{ padding: "0.25rem 0.5rem", fontSize: "0.8rem" }}
            >
              {ex.label}
            </button>
          ))}
        </div>
      </div>

      <form onSubmit={handleSubmit}>
        <label>
          Prompt {IS_DEMO_ONLY ? "(select a curated case above to replay its recorded run)" : ""}
          <textarea
            rows={3}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            required
            disabled={submitting || IS_DEMO_ONLY}
          />
        </label>

        <fieldset>
          <legend>Selectable Free-Tier Models ({models.length} available, max 6)</legend>
          {modelsLoading ? (
            <p>Loading...</p>
          ) : models.length === 0 ? (
            <p>No results returned.</p>
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(280px, 1fr))", gap: "0.35rem" }}>
              {models.map((m) => (
                <label key={m.model_id} style={{ display: "flex", alignItems: "center", gap: "0.4rem", margin: 0 }}>
                  <input
                    type="checkbox"
                    checked={selectedModels.includes(m.model_id)}
                    onChange={() => toggleModel(m.model_id)}
                    disabled={submitting}
                  />
                  <span style={MONO}>{m.model_id}</span>
                  <small>({m.provider})</small>
                </label>
              ))}
            </div>
          )}
        </fieldset>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: "0.75rem" }}>
          <label>
            Category
            <input type="text" value={category} onChange={(e) => setCategory(e.target.value)} disabled={submitting} />
          </label>
          <label>
            Priority (1-10)
            <input type="number" min={1} max={10} value={priority} onChange={(e) => setPriority(Number(e.target.value))} disabled={submitting} />
          </label>
          <label>
            Temperature (0-2)
            <input type="number" min={0} max={2} step={0.1} value={temperature} onChange={(e) => setTemperature(e.target.value)} disabled={submitting} />
          </label>
          <label>
            Max Tokens (32-2048)
            <input type="number" min={32} max={2048} value={maxTokens} onChange={(e) => setMaxTokens(Number(e.target.value))} disabled={submitting} />
          </label>
        </div>

        <div style={{ display: "flex", gap: "0.75rem" }}>
          <button type="submit" disabled={submitting || selectedModels.length === 0}>
            {submitting ? "Loading..." : IS_DEMO_ONLY ? "Replay Execution" : "Submit"}
          </button>
          <button type="button" className="secondary outline" onClick={handleReset} disabled={submitting}>
            Reset
          </button>
        </div>
      </form>

      {replayIndex >= 0 && (
        <section style={{ margin: "1rem 0", border: "1px solid var(--pico-muted-border-color, #d4d4d8)", padding: "0.75rem" }}>
          <strong>Simulated Execution Lifecycle Replay ({replayIndex + 1}/{REPLAY_STEPS.length})</strong>
          <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.25rem", fontSize: "0.85rem" }}>
            {REPLAY_STEPS.slice(0, replayIndex + 1).map((s) => (
              <li key={s.stage}>
                <strong>{s.stage}:</strong> {s.detail}
              </li>
            ))}
          </ul>
        </section>
      )}

      <RequestMetaBar meta={meta} resultCount={job ? job.results.length : null} />
      <ErrorBanner error={error} />

      {polling && <p>Loading... (polling job status)</p>}

      {job && (
        <section>
          <h2>Job Result {IS_DEMO_ONLY ? "(Recorded Fixture)" : ""}</h2>
          <KeyValueList
            items={[
              { label: "job_id", value: job.job_id, mono: true },
              { label: "status", value: job.status, mono: true },
              { label: "category", value: job.category },
              { label: "created_at", value: job.created_at, mono: true },
              { label: "completed_at", value: job.completed_at ?? "null", mono: true },
              { label: "winner", value: job.winner ?? "null", mono: true },
              { label: "fastest_model", value: job.fastest_model ?? "null", mono: true },
            ]}
          />

          <EvaluationCharts results={job.results} />

          <h3 style={{ marginTop: "1rem" }}>Model Results</h3>
          {job.results.length === 0 ? (
            <p>No results returned.</p>
          ) : (
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th style={TABLE_CELL}>Model</th>
                    <th style={TABLE_CELL}>Provider</th>
                    <th style={TABLE_CELL}>Latency (ms)</th>
                    <th style={TABLE_CELL}>Total Tokens</th>
                    <th style={TABLE_CELL}>Score Total</th>
                    <th style={TABLE_CELL}>Judge</th>
                    <th style={TABLE_CELL}>Response / Error</th>
                  </tr>
                </thead>
                <tbody>
                  {job.results.map((r) => (
                    <tr key={r.model}>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{r.model}</td>
                      <td style={TABLE_CELL}>{r.provider ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{r.latency_ms ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{r.tokens_used ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{r.scores?.total ?? "-"}</td>
                      <td style={{ ...TABLE_CELL, ...MONO }}>{r.scores?.judge_model ?? "-"}</td>
                      <td style={TABLE_CELL}>
                        {r.error_message ? (
                          <span style={MONO}>
                            {r.error_kind || "error"}: {r.error_message}
                          </span>
                        ) : (
                          <div style={{ whiteSpace: "pre-wrap", fontSize: "0.9rem" }}>{r.response ?? "-"}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <JsonResponseView data={job} />
        </section>
      )}
    </div>
  );
}
