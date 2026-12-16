import type { Metadata } from "next";
import "./globals.css";
import { AppProvider } from "@/lib/app-context";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "ModelBench — LLM Evaluation, Benchmarking & Observability",
  description:
    "Distributed LLM evaluation, LLM-as-a-judge scoring, regression monitoring, and real-time worker observability platform.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body>
        <AppProvider>
          <AppShell>{children}</AppShell>
        </AppProvider>
      </body>
    </html>
  );
}
