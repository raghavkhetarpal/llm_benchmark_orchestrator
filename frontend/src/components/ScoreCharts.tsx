"use client";

import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { JobResult } from "@/lib/types";

const COLORS = ["#2563eb", "#059669", "#d97706", "#7c3aed", "#db2777"];

function shortModelName(name: string): string {
  const clean = name.replace(":free", "").split("/").pop() || name;
  return clean.length > 18 ? clean.slice(0, 17) + "..." : clean;
}

export function EvaluationCharts({ results }: { results: JobResult[] }) {
  const scored = results.filter((r) => r.scores && r.scores.total !== null);
  if (scored.length === 0) return null;

  const dimensions = ["accuracy", "relevance", "coherence", "safety", "conciseness"] as const;
  const radarData = dimensions.map((dim) => {
    const row: Record<string, string | number> = {
      dimension: dim.charAt(0).toUpperCase() + dim.slice(1),
    };
    scored.forEach((r) => {
      row[r.model] = r.scores?.[dim] ?? 0;
    });
    return row;
  });

  const barData = scored.map((r) => ({
    model: shortModelName(r.model),
    total: r.scores?.total ?? 0,
    latency_s: r.latency_ms ? Number((r.latency_ms / 1000).toFixed(2)) : 0,
  }));

  const boxStyle: React.CSSProperties = {
    border: "1px solid var(--pico-muted-border-color, #d4d4d8)",
    padding: "0.75rem",
  };

  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: "1rem", margin: "1rem 0" }}>
      <div style={boxStyle}>
        <h3 style={{ fontSize: "0.95rem", marginBottom: "0.25rem" }}>5-Dimension Rubric Comparison</h3>
        <p style={{ fontSize: "0.8rem", marginBottom: "0.5rem" }}>
          Fixed Groq judge (openai/gpt-oss-120b) scores on a 1-10 scale.
        </p>
        <div style={{ width: "100%", height: "240px" }}>
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart data={radarData}>
              <PolarGrid />
              <PolarAngleAxis dataKey="dimension" tick={{ fontSize: 11 }} />
              <PolarRadiusAxis domain={[0, 10]} tick={{ fontSize: 10 }} />
              {scored.map((r, idx) => (
                <Radar
                  key={r.model}
                  name={shortModelName(r.model)}
                  dataKey={r.model}
                  stroke={COLORS[idx % COLORS.length]}
                  fill={COLORS[idx % COLORS.length]}
                  fillOpacity={0.15}
                />
              ))}
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Tooltip />
            </RadarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div style={boxStyle}>
        <h3 style={{ fontSize: "0.95rem", marginBottom: "0.25rem" }}>Quality Score (1-10) &amp; Latency (s)</h3>
        <p style={{ fontSize: "0.8rem", marginBottom: "0.5rem" }}>
          Composite rubric score compared alongside end-to-end latency in seconds.
        </p>
        <div style={{ width: "100%", height: "240px" }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={barData} margin={{ top: 8, right: 12, left: 0, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="model" interval={0} tick={{ fontSize: 10 }} />
              <YAxis yAxisId="left" domain={[0, 10]} tick={{ fontSize: 11 }} />
              <YAxis yAxisId="right" orientation="right" tick={{ fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar yAxisId="left" dataKey="total" name="Quality (1-10)" fill="#2563eb" />
              <Bar yAxisId="right" dataKey="latency_s" name="Latency (s)" fill="#059669" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
