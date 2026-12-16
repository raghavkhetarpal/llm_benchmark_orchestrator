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

const COLORS = ["#3b82f6", "#10b981", "#f59e0b", "#a855f7", "#ec4899", "#06b6d4"];

function shortModelName(name: string): string {
  const clean = name.replace(":free", "").split("/").pop() || name;
  return clean.length > 18 ? clean.slice(0, 17) + "…" : clean;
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
    fullModel: r.model,
    total: r.scores?.total ?? 0,
    latency_s: r.latency_ms ? Number((r.latency_ms / 1000).toFixed(2)) : 0,
  }));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <h3 className="text-sm font-medium mb-1">5-Dimension Rubric Comparison</h3>
        <p className="text-xs text-[var(--text-muted)] mb-3">
          LLM-as-a-judge estimates (1–10 scale) across accuracy, relevance, coherence, safety, conciseness.
        </p>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart data={radarData}>
              <PolarGrid stroke="#27272a" />
              <PolarAngleAxis dataKey="dimension" tick={{ fill: "#a1a1aa", fontSize: 11 }} />
              <PolarRadiusAxis domain={[0, 10]} tick={{ fill: "#71717a", fontSize: 10 }} />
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

      <div className="p-4 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
        <h3 className="text-sm font-medium mb-1">Quality Score (1–10) &amp; Latency (s)</h3>
        <p className="text-xs text-[var(--text-muted)] mb-3">
          Composite judge score (left) compared alongside end-to-end response time in seconds (right).
        </p>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={barData} margin={{ top: 8, right: 12, left: 0, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#27272a" />
              <XAxis dataKey="model" interval={0} tick={{ fill: "#a1a1aa", fontSize: 10 }} />
              <YAxis yAxisId="left" domain={[0, 10]} tick={{ fill: "#a1a1aa", fontSize: 11 }} />
              <YAxis yAxisId="right" orientation="right" tick={{ fill: "#10b981", fontSize: 11 }} />
              <Tooltip />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              <Bar yAxisId="left" dataKey="total" name="Quality (1-10)" fill="#3b82f6" radius={[4, 4, 0, 0]} />
              <Bar yAxisId="right" dataKey="latency_s" name="Latency (s)" fill="#10b981" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
