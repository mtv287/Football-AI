import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppShell } from "@/components/layout/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "FOOTBALL AI · Local Tactical Analytics Studio",
  description:
    "Local-first football computer vision, open football statistics, grounded hybrid RAG chat, and two-layer tactical reports.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-canvas text-slate-100 antialiased selection:bg-emerald-500/30 selection:text-emerald-100">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
