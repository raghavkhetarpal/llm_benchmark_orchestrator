import type { Metadata } from "next";
import { AppShell } from "@/components/AppShell";
import { AppProvider } from "@/lib/app-context";

export const metadata: Metadata = {
  title: "ModelBench — Pre-Release LLM Regression & Orchestration Platform",
  description:
    "Matched-prompt LLM evaluation, Redis Streams durable job scheduling, quota control, and pre-release regression checks.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" data-theme="light">
      <head>
        <link
          rel="stylesheet"
          href="https://cdn.jsdelivr.net/npm/@picocss/pico@2/css/pico.min.css"
        />
      </head>
      <body>
        <AppProvider>
          <AppShell>{children}</AppShell>
        </AppProvider>
      </body>
    </html>
  );
}
