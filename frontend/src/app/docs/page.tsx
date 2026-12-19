"use client";

import React from "react";
import { KeyValueList, MONO, TABLE_CELL } from "@/components/UiPrimitives";

const ENDPOINTS = [
  ["GET", "/health", "PostgreSQL, Redis, and worker pool status"],
  ["GET", "/models", "Registered free-tier models and judge chain"],
  ["GET", "/providers", "Provider credential and quota configuration status"],
  ["GET", "/datasets", "Built-in versioned benchmark datasets (support-regression-5, core-eval-7)"],
  ["POST", "/benchmark/run", "Submit a matched-prompt multi-model job (transactional outbox + idempotency)"],
  ["GET", "/benchmark/{job_id}", "Poll job status, responses, and scores"],
  ["GET", "/benchmark/history", "List persisted benchmark jobs"],
  ["POST", "/benchmark/compare", "Submit Prompt A vs Prompt B comparison"],
  ["POST", "/experiments", "Submit a batch experiment"],
  ["GET", "/experiments", "List batch experiments"],
  ["GET", "/metrics/overview", "Aggregate evaluation and latency statistics"],
  ["GET", "/metrics/leaderboard", "Model leaderboard metrics"],
  ["GET", "/metrics/queue", "Queue depth and worker utilization"],
  ["GET", "/metrics/quota", "Shared Redis provider quota counters"],
  ["GET", "/alerts", "Regression alerts"],
];

export default function DocsPage() {
  return (
    <div>
      <h1>ModelBench Technical Documentation</h1>

      <h2>1. Demo Mode vs. Local Live-Inference Mode</h2>
      <KeyValueList
        items={[
          { label: "Public Vercel Demo", value: "NEXT_PUBLIC_DEMO_ONLY=true serves sanitized recorded fixtures and simulated replay telemetry with zero external API keys or localhost calls." },
          { label: "Local Live Mode", value: "Docker Compose runs FastAPI + PostgreSQL/TimescaleDB + Redis Streams + independent worker processes calling free-tier Groq, Gemini, and OpenRouter APIs." },
        ]}
      />

      <h2 style={{ marginTop: "1.25rem" }}>2. Distributed Backend Architecture &amp; Guarantees</h2>
      <ul>
        <li>
          <strong>Durable Submission:</strong> <span style={MONO}>POST /benchmark/run</span>, <span style={MONO}>/benchmark/compare</span>, and <span style={MONO}>/experiments</span> persist jobs, <span style={MONO}>job_outbox</span> rows, and <span style={MONO}>(idempotency_key, endpoint)</span> <span style={MONO}>request_hash</span> fingerprints in one PostgreSQL transaction.
        </li>
        <li>
          <strong>Delivery Semantics:</strong> Redis Streams (<span style={MONO}>XREADGROUP</span> + <span style={MONO}>XAUTOCLAIM</span> + owner-fenced Lua <span style={MONO}>ack_if_owner</span>) plus PostgreSQL <span style={MONO}>UNIQUE(job_id, model)</span> provide <em>at-least-once external provider execution</em> and <em>idempotent result persistence</em> (zero lost logical jobs, zero duplicate DB rows in 4/4 <span style={MONO}>SIGKILL</span> crash-injection tests).
        </li>
        <li>
          <strong>Shared Quota &amp; Fairness:</strong> Redis Lua <span style={MONO}>QuotaManager</span> enforces cross-worker RPM, 90% TPM reservation, daily RPD, and <span style={MONO}>Retry-After</span> cooldowns; <span style={MONO}>RATE_LIMIT_MAX_RETRIES=1</span> prevents 429 retry storms.
        </li>
        <li>
          <strong>Fixed-Judge Scoring:</strong> <span style={MONO}>JUDGE_STRICT=true</span> pins evaluation to Groq <span style={MONO}>openai/gpt-oss-120b</span> with <span style={MONO}>response_format=json_object</span>, prompt-injection tag escaping, and empty-response rejection.
        </li>
      </ul>

      <h2 style={{ marginTop: "1.25rem" }}>3. Backend API Endpoints</h2>
      <table>
        <thead>
          <tr>
            <th style={TABLE_CELL}>Method</th>
            <th style={TABLE_CELL}>Path</th>
            <th style={TABLE_CELL}>Description</th>
          </tr>
        </thead>
        <tbody>
          {ENDPOINTS.map(([method, path, desc]) => (
            <tr key={`${method}-${path}`}>
              <td style={{ ...TABLE_CELL, ...MONO }}>{method}</td>
              <td style={{ ...TABLE_CELL, ...MONO }}>{path}</td>
              <td style={TABLE_CELL}>{desc}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
