"use client";

import React, { useState } from "react";
import type { ApiError, ApiResponseMeta } from "@/lib/api";

export const MONO: React.CSSProperties = {
  fontFamily:
    'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
};

export const TABLE_CELL: React.CSSProperties = {
  border: "1px solid var(--pico-muted-border-color, #d4d4d8)",
  padding: "0.45rem 0.6rem",
  verticalAlign: "top",
};

export function RequestMetaBar({
  meta,
  resultCount,
}: {
  meta: ApiResponseMeta | null;
  resultCount: number | null;
}) {
  if (!meta) return null;
  return (
    <p style={{ ...MONO, fontSize: "0.85rem", marginBottom: "0.75rem" }}>
      HTTP {meta.status} | {meta.latencyMs} ms
      {resultCount !== null ? ` | ${resultCount} result(s)` : ""}
    </p>
  );
}

export function ErrorBanner({ error }: { error: ApiError | string | null }) {
  if (!error) return null;
  const isApi = typeof error !== "string";
  const message = isApi ? error.message : error;
  const status = isApi ? error.status : null;
  const latencyMs = isApi ? error.latencyMs : null;
  const rawBody = isApi ? error.rawBody : null;

  return (
    <div
      role="alert"
      style={{
        border: "1px solid #b91c1c",
        padding: "0.75rem",
        marginBottom: "1rem",
      }}
    >
      <p style={{ margin: 0, fontWeight: 600 }}>
        Error: {message}
      </p>
      {status !== null && (
        <p style={{ ...MONO, fontSize: "0.85rem", margin: "0.25rem 0" }}>
          HTTP {status}
          {latencyMs !== null ? ` | ${latencyMs} ms` : ""}
        </p>
      )}
      {rawBody && (
        <pre style={{ ...MONO, fontSize: "0.8rem", margin: "0.5rem 0 0", overflowX: "auto" }}>
          {rawBody}
        </pre>
      )}
    </div>
  );
}

export function JsonResponseView({ data }: { data: unknown }) {
  const [copied, setCopied] = useState(false);
  if (data === null || data === undefined) return null;

  const formatted = JSON.stringify(data, null, 2);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(formatted);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <section style={{ marginTop: "1rem" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.4rem" }}>
        <strong>JSON Response</strong>
        <button type="button" className="secondary outline" onClick={handleCopy} style={{ padding: "0.25rem 0.6rem", fontSize: "0.85rem" }}>
          {copied ? "Copied" : "Copy JSON"}
        </button>
      </div>
      <pre style={{ ...MONO, fontSize: "0.8rem", maxHeight: "360px", overflow: "auto", border: "1px solid var(--pico-muted-border-color, #d4d4d8)", padding: "0.75rem" }}>
        {formatted}
      </pre>
    </section>
  );
}

export function KeyValueList({
  items,
}: {
  items: Array<{ label: string; value: React.ReactNode; mono?: boolean }>;
}) {
  return (
    <dl style={{ display: "grid", gridTemplateColumns: "minmax(160px, 240px) 1fr", gap: "0.35rem 1rem", border: "1px solid var(--pico-muted-border-color, #d4d4d8)", padding: "0.75rem" }}>
      {items.map((item) => (
        <React.Fragment key={item.label}>
          <dt style={{ fontWeight: 600, margin: 0 }}>{item.label}</dt>
          <dd style={{ margin: 0, ...(item.mono ? MONO : {}) }}>{item.value}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}
