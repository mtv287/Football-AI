import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppShell } from "@/components/layout/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "FOOTBALL AI · Tactical Analytics Studio",
  description:
    "Local-first football computer vision, open football statistics, grounded hybrid RAG chat, and two-layer tactical reports.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-canvas text-[#f1f5f9] antialiased selection:bg-emerald-500/25 selection:text-white">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
