import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const DESKTOP_API_ORIGIN = "http://127.0.0.1:8000";
const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const require = createRequire(import.meta.url);
const nextBin = require.resolve("next/dist/bin/next");

const configuredBase = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").trim();
const apiBase = configuredBase || DESKTOP_API_ORIGIN;

let parsedOrigin = "";
try {
  const parsed = new URL(apiBase);
  if (
    parsed.protocol === "http:" &&
    !parsed.username &&
    !parsed.password &&
    !parsed.search &&
    !parsed.hash &&
    (parsed.pathname === "/" || parsed.pathname === "")
  ) {
    parsedOrigin = parsed.origin;
  }
} catch {
  parsedOrigin = "";
}

if (parsedOrigin !== DESKTOP_API_ORIGIN) {
  console.error(
    `Refusing desktop build: NEXT_PUBLIC_API_BASE_URL must be '${DESKTOP_API_ORIGIN}' ` +
      `to match tauri.conf.json CSP connect-src (got '${apiBase}').`,
  );
  process.exit(1);
}

const env = {
  ...process.env,
  FAI_TAURI_BUILD: "1",
  NEXT_PUBLIC_API_BASE_URL: parsedOrigin,
  NEXT_TELEMETRY_DISABLED: "1",
};

const result = spawnSync(process.execPath, [nextBin, "build"], {
  cwd: frontendDir,
  env,
  stdio: "inherit",
});

if (result.error) {
  console.error("Failed to invoke Next.js static desktop build:", result.error);
  process.exit(1);
}
process.exit(result.status ?? 1);
