import { readFileSync } from "node:fs";
import type { NextConfig } from "next";

const appVersion = (
  JSON.parse(readFileSync(new URL("./package.json", import.meta.url), "utf8")) as {
    version: string;
  }
).version;

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);

function resolveBackendOrigin(): string {
  const raw = (process.env.FAI_BACKEND_ORIGIN ?? "http://127.0.0.1:8000").trim();
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`Invalid FAI_BACKEND_ORIGIN URL: ${raw}`);
  }
  if (
    parsed.protocol !== "http:" ||
    !LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase()) ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    (parsed.pathname !== "/" && parsed.pathname !== "")
  ) {
    throw new Error(
      `FAI_BACKEND_ORIGIN must be a bare loopback http:// origin without credentials or path (got ${raw})`,
    );
  }
  return parsed.origin;
}

const isDesktopExport = process.env.FAI_TAURI_BUILD === "1";
const backendOrigin = isDesktopExport ? "" : resolveBackendOrigin();
const isDev = process.env.NODE_ENV !== "production";

// Next.js App Router static hydration requires 'unsafe-inline' for bootstrap scripts;
// 'unsafe-eval' is restricted strictly to development HMR. Zero dangerouslySetInnerHTML exists.
const cspDirectives = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' blob: https://crests.football-data.org https://r2.thesportsdb.com https://www.thesportsdb.com https://thesportsdb.com",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

// Block DNS-rebinding requests whose Host header is not loopback before Next.js rewrites proxy them
// with changeOrigin: true. Uses header matching without named groups so no extra query params are injected.
const LOOPBACK_HOST_CONDITION = [
  { type: "header" as const, key: "host", value: "(?:127\\.0\\.0\\.1|localhost)(?::\\d+)?" },
];

const nextConfig: NextConfig = {
  poweredByHeader: false,
  env: {
    NEXT_PUBLIC_APP_VERSION: appVersion,
  },
  images: {
    unoptimized: true,
  },
  ...(isDesktopExport
    ? {
        output: "export" as const,
        trailingSlash: true,
      }
    : {
        experimental: {
          // Accommodates local Ollama cold load (~48s) and FAI_OLLAMA_TIMEOUT_S=120s.
          proxyTimeout: 130_000,
          // Accommodates backend FAI_VIDEO_MAX_UPLOAD_BYTES (250 MB) + multipart envelope slack.
          middlewareClientMaxBodySize: "260mb",
        },
        async redirects() {
          return [
            {
              source: "/videos/jobs/:jobId([A-Za-z0-9._:%-]+)",
              has: LOOPBACK_HOST_CONDITION,
              destination: "/videos/job?id=:jobId",
              permanent: false,
            },
            {
              source: "/matches/:matchId((?!detail(?:/|$))[A-Za-z0-9._:%-]+)",
              has: LOOPBACK_HOST_CONDITION,
              destination: "/matches/detail?id=:matchId",
              permanent: false,
            },
            {
              source: "/teams/:teamId((?!detail(?:/|$))[A-Za-z0-9._:%-]+)",
              has: LOOPBACK_HOST_CONDITION,
              destination: "/teams/detail?id=:teamId",
              permanent: false,
            },
            {
              source: "/players/:playerId((?!detail(?:/|$))[A-Za-z0-9._:%-]+)",
              has: LOOPBACK_HOST_CONDITION,
              destination: "/players/detail?id=:playerId",
              permanent: false,
            },
          ];
        },
        async rewrites() {
          return [
            {
              source: "/health",
              has: LOOPBACK_HOST_CONDITION,
              destination: `${backendOrigin}/health`,
            },
            {
              source: "/api/v1/:path*",
              has: LOOPBACK_HOST_CONDITION,
              destination: `${backendOrigin}/api/v1/:path*`,
            },
          ];
        },
        async headers() {
          return [
            {
              // Exclude exact proxied FastAPI prefixes so backend headers stay untouched.
              source: "/((?!api/v1(?:/|$)|health(?:/|$)).*)",
              headers: [
                { key: "Content-Security-Policy", value: cspDirectives },
                { key: "X-Content-Type-Options", value: "nosniff" },
                { key: "X-Frame-Options", value: "DENY" },
                { key: "Referrer-Policy", value: "no-referrer" },
                { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
                { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
                { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
              ],
            },
          ];
        },
      }),
};

export default nextConfig;
