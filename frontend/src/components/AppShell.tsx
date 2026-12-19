"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { API_BASE, IS_DEMO_ONLY, apiRequest } from "@/lib/api";
import { useAppContext } from "@/lib/app-context";
import { MONO } from "@/components/UiPrimitives";

const NAV_ITEMS = [
  { href: "/", label: "Overview" },
  { href: "/playground", label: "Playground" },
  { href: "/experiments", label: "Experiments" },
  { href: "/ab-testing", label: "A/B" },
  { href: "/leaderboard", label: "Leaderboard" },
  { href: "/monitor", label: "Monitor" },
  { href: "/alerts", label: "Alerts" },
  { href: "/history", label: "History" },
  { href: "/settings", label: "Models" },
  { href: "/docs", label: "Docs" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { theme, toggleTheme } = useAppContext();
  const [healthStatus, setHealthStatus] = useState<string>(IS_DEMO_ONLY ? "demo" : "checking");

  useEffect(() => {
    if (IS_DEMO_ONLY) {
      setHealthStatus("demo");
      return;
    }
    let active = true;
    apiRequest<{ status: string }>("/health")
      .then(({ data }) => {
        if (active) setHealthStatus(data.status || "ok");
      })
      .catch((err) => {
        if (active) setHealthStatus(err?.status ? `http-${err.status}` : "unreachable");
      });
    return () => {
      active = false;
    };
  }, [pathname]);

  return (
    <div style={{ maxWidth: "1024px", margin: "0 auto", padding: "0 1rem 2.5rem" }}>
      <header
        style={{
          borderBottom: "1px solid var(--pico-muted-border-color, #d4d4d8)",
          padding: "0.5rem 0",
          marginBottom: "1.25rem",
        }}
      >
        <nav
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: "0.5rem",
            flexWrap: "wrap",
          }}
        >
          <ul
            style={{
              display: "flex",
              alignItems: "center",
              gap: "0.45rem",
              margin: 0,
              padding: 0,
              listStyle: "none",
              flexWrap: "wrap",
            }}
          >
            <li style={{ padding: 0, margin: 0 }}>
              <Link
                href="/"
                style={{ fontWeight: 700, fontSize: "0.88rem", textDecoration: "none", padding: "0.2rem 0.3rem", margin: 0 }}
              >
                ModelBench
              </Link>
            </li>
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.href;
              return (
                <li key={item.href} style={{ padding: 0, margin: 0 }}>
                  <Link
                    href={item.href}
                    style={{
                      fontSize: "0.78rem",
                      padding: "0.2rem 0.25rem",
                      margin: 0,
                      fontWeight: active ? 700 : 400,
                      textDecoration: active ? "underline" : "none",
                    }}
                  >
                    {item.label}
                  </Link>
                </li>
              );
            })}
          </ul>
          <div style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
            <span style={{ ...MONO, fontSize: "0.72rem", whiteSpace: "nowrap" }}>
              {IS_DEMO_ONLY ? "[demo] static-fixtures" : `[${healthStatus}] ${API_BASE}`}
            </span>
            <button
              type="button"
              className="secondary outline"
              onClick={toggleTheme}
              style={{ padding: "0.15rem 0.45rem", fontSize: "0.75rem", margin: 0 }}
            >
              {theme === "light" ? "Dark" : "Light"}
            </button>
          </div>
        </nav>
      </header>

      {IS_DEMO_ONLY && (
        <div
          style={{
            border: "1px solid var(--pico-muted-border-color, #d4d4d8)",
            padding: "0.55rem 0.75rem",
            marginBottom: "1rem",
            fontSize: "0.85rem",
          }}
        >
          <strong>Public Standalone Demo Mode:</strong> Displaying recorded free-tier benchmark runs
          (<span style={MONO}>support-regression-5 v1.0.0</span>) and clearly labeled simulated execution
          telemetry. Arbitrary live LLM API calls are disabled; no API keys are stored or uploaded.
        </div>
      )}

      <main>{children}</main>
    </div>
  );
}
