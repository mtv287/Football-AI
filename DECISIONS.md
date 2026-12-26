# Architecture Decision Log

Format: ID · date · status · decision · context · consequences.

## D-001 · 2026-12-22 · Accepted · Python 3.13 instead of 3.11
- **Context:** The spec preferred Python 3.11. The machine's default interpreter is 3.15.2, and PyTorch has no stable Windows CUDA wheels for it. Python 3.13.6 is already installed and supported by PyTorch 2.16, Ultralytics and FastAPI.
- **Decision:** Use Python 3.13.6 in a project venv (`backend/.venv`), created with `py -3.13 -m venv`.
- **Consequences:** No extra interpreter install. Always use the venv, never the global `python` (3.15). `scripts/verify_env.py` checks the version is between 3.11 and 3.14.

## D-002 · 2026-12-22 · Accepted · PyTorch 2.16.0 + CUDA 13.2 wheels (cu132)
- **Context:** Driver 621.24 supports CUDA up to 13.5. The `cu132` index publishes torch 2.16.0 for cp313/win_amd64.
- **Decision:** `pip install torch==2.16.0 torchvision --index-url https://download.pytorch.org/whl/cu132`.
- **Consequences:** No CUDA Toolkit or nvcc needed, because the wheels bundle the runtime. Plain `pip install torch` must never be used: it would install the CPU-only build.

## D-003 · 2026-12-22 · Accepted · Ultralytics YOLO (AGPL-3.0) for detection
- **Context:** Ultralytics is the most practical nano detector + tracker (ByteTrack built in) for 6 GB VRAM. License is AGPL-3.0.
- **Decision:** Accept AGPL for local/personal use. Weights come only from official Ultralytics release assets.
- **Consequences:** Distributing a closed-source desktop build would need an Ultralytics Enterprise license, or a switch to an Apache-2.0 detector (RT-DETR, YOLOX, RTMDet). Revisit before Phase 7 packaging.

## D-004 · 2026-12-22 · Accepted · Ollama + Qwen3 1.7B (Q4_K_M) as the local LLM
- **Context:** No paid APIs allowed. 6 GB VRAM, about 1.2 GB of it already used by the desktop.
- **Decision:** Ollama (MIT) serving `qwen3:1.7b` (Apache-2.0). Models stored in `F:\AI\ollama-models` (`OLLAMA_MODELS`). `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`. Ollama stays on 127.0.0.1 (`OLLAMA_HOST` never set to 0.0.0.0).
- **Consequences:** Qwen3 "thinking" mode is off by default (`think=false`) for latency. `num_ctx=2048`.

## D-005 · 2026-12-22 · Accepted · MinGit (portable, per-user) instead of the Git installer
- **Context:** `winget install Git.Git` needs elevation and failed with exit code 1 in the agent session (UAC not completed).
- **Decision:** Install the official MinGit 2.56.1.2 zip from git-for-windows GitHub releases (SHA-256 verified) into `%LOCALAPPDATA%\Programs\MinGit` and add it to the user PATH.
- **Consequences:** CLI git only (no Git GUI/Bash). The full installer can be run later by the user if wanted.

## D-006 · 2026-12-22 · Accepted · Single-process FastAPI with in-process concurrency limits (Phase 1)
- **Context:** 1–5 users, a single GPU, and no Redis/Celery wanted at this stage.
- **Decision:** `asyncio.Semaphore` limits: LLM = 1 concurrent request, GPU jobs = 1. A durable job queue gets designed in Phase 2, when video jobs exist.
- **Consequences:** Simple and testable. Limits do not survive restarts and do not span processes, which is acceptable for Phase 1.

## D-007 · 2026-12-22 · Accepted · SQLite / no DB in Phase 1; PostgreSQL + pgvector deferred to Phase 3
- **Context:** Phase 1 has no persistent domain data.
- **Decision:** No database in Phase 1.
- **Consequences:** Phase 3 decides how to install PostgreSQL (native Windows vs. Docker).

## D-008 · 2026-12-23 · Accepted · Localhost security hardening before auth (Phase 1)
- **Context:** Phase 1 has no user authentication yet, so a malicious webpage visited by the user could attempt DNS rebinding or cross-site simple POSTs against `127.0.0.1:8000`, or starve the single GPU via oversized prompts/responses.
- **Decision:** Enforce `TrustedHostMiddleware` (`127.0.0.1`, `localhost`), non-wildcard CORS allowlist, 64 KB body-size cap, server-controlled `system` prompt (client roles limited to `user`/`assistant`), `num_predict=512`, `chat_max_total_chars=8000`, bounded FIFO limiter with wait timeout, loopback-only `ollama_base_url` (unless `FAI_OLLAMA_ALLOW_REMOTE=true`), and `trust_env=False` on `httpx.AsyncClient`.
- **Consequences:** Strong localhost baseline. Full auth, TLS, and per-user rate limiting remain mandatory before any non-localhost exposure.

## D-009 · 2026-12-23 · Accepted · `yolo11n.pt` as initial Phase 2 baseline over `yolo26n.pt`
- **Context:** Both nano models were benchmarked on RTX 3050 (`imgsz=640`, FP16, `batch=1`, 100 iters). `yolo11n.pt` ran at 14.92 ms mean (67.0 FPS equiv., 40.3 MB peak Torch VRAM) vs. `yolo26n.pt` at 16.18 ms mean (61.8 FPS equiv., 41.0 MB). On `football1.mp4` @ `640`, `yolo11n.pt` also found more players/ball (9.95 vs 9.47 persons/frame).
- **Decision:** Use `yolo11n.pt` with configurable per-job `imgsz` (`640` default, `320..1280` stride 32).
- **Consequences:** Fast baseline with minimal VRAM; users can request `960` or `1280` for higher player/ball recall at ~5s per 30s clip.

## D-010 · 2026-12-24 · Accepted · Isolated CV worker subprocess (`python -m app.cv.worker`)
- **Context:** PyTorch retains a ~300–500 MB CUDA context on Windows WDDM until process exit, and importing `torch` bloats FastAPI RSS.
- **Decision:** Run every CV job inside a dedicated short-lived subprocess spawned by `SubprocessCVRunner` behind `app.state.gpu_limiter`, optionally unloading Ollama (`keep_alive=0`) after coordinating with `llm_limiter`.
- **Consequences:** FastAPI stays ~60–84 MB RSS with zero `torch` import; 100% of CUDA context VRAM is reclaimed on job exit; worker crashes never bring down the API.

## D-011 · 2026-12-24 · Accepted · Decoupled player-only ByteTrack + raw YOLO ball detections
- **Context:** Initial benchmark of `model.track(tracker="bytetrack.yaml")` on `football1.mp4` dropped ball detections to `0/151` across all resolutions because fast-moving balls have ~0 frame-to-frame IoU at 5 FPS and are rejected by ByteTrack's confirmation gate.
- **Decision:** Run a single `model.predict()` forward pass per frame for `[person, sports ball]`, track only `person` boxes in `BYTETracker` (`lap`, BSD-2-Clause), and preserve raw `sports ball` detections directly.
- **Consequences:** Zero extra GPU inference cost, no player/ball track ID mixing, and recovered `4` (`640`) / `8` (`960`) / `13` (`1280`) ball detections on `football1.mp4`. Still limited by generic COCO small-ball recall (~2–8.6%), tracked transparently via `ball_detection_ratio` in job provenance.

## D-012 · 2026-12-24 · Accepted · SQLite WAL repository prototype behind `AnalysisRepository` Protocol
- **Context:** Phase 2 needs durable storage for videos, jobs, chunked detections, tracks, and heatmaps without blocking on Phase 3 PostgreSQL setup.
- **Decision:** SQLite with `journal_mode=WAL` (set in `init_db`), `busy_timeout=15000`, `BEGIN IMMEDIATE` writes, composite FK `(job_id, track_id) -> tracks`, CHECK constraints, explicit column lists, and atomic `persist_chunk` transactions behind `AnalysisRepository`.
- **Consequences:** Concurrent API reads + worker writes work cleanly on Windows; Phase 3 PostgreSQL + pgvector implementation swaps behind the same protocol (translate `AUTOINCREMENT` -> `IDENTITY`, `REAL` -> `DOUBLE PRECISION`, `TEXT` JSON/timestamps -> `JSONB`/`TIMESTAMPTZ`, SQLite `MIN/MAX` -> `LEAST/GREATEST`).

## D-013 · 2026-12-24 · Accepted · OpenCV HSV-masked CIELAB KMeans & OpenCV PNG heatmaps
- **Context:** Avoid heavy extra ML/plotting dependencies (`scikit-learn`, `matplotlib`) in the lean Phase 2 backend.
- **Decision:** Classify player tracks with `cv2.kmeans(K=2)` on grass-masked upper-torso CIELAB medians (rejecting singleton referee/GK outliers and low-margin tracks as `"unknown"`), and render `image_normalized` density heatmaps via `cv2.GaussianBlur` + `cv2.applyColorMap` + atomic `cv2.imencode`.
- **Consequences:** Zero extra packages beyond OpenCV/NumPy; all team & heatmap outputs are explicitly tagged `estimated` and `image_normalized` (homography pitch mapping deferred to Phase 4).

## D-014 · 2026-12-24 · Accepted · Keep SQLite WAL behind `FootballDataRepository` Protocol in Phase 3; defer PostgreSQL + `pgvector` to Phase 4
- **Context:** Phase 3 focuses on ingesting, normalizing, and serving real football data with strict provenance without requiring a local PostgreSQL service before RAG vector search (`pgvector`) is needed.
- **Decision:** Keep SQLite WAL (`data/football_ai.db`) with `FootballDataRepository` Protocol + `SQLiteFootballDataRepository` (pre-deduplicated atomic sync-run + bundle transactions, `PRAGMA query_only = ON` snapshot reads, `NULLS LAST` ordering, `ON CONFLICT(source_name, external_id)` upserts, and index-aligned queries). Defer PostgreSQL + `pgvector` migration to Phase 4 when both repositories swap behind their Protocols.
- **Consequences:** Zero external database runtime required in Phase 3. Phase 4 migration notes: keep deterministic slug entity IDs (`leagues/teams/players/matches.id`) as `TEXT`, migrate `data_sync_runs.id` to `UUID`, timestamps to `TIMESTAMPTZ`, `*_json` to `JSONB`, add `pg_trgm` GIN indexes for name search, and add lease/heartbeat columns before running multi-worker syncs.

## D-015 · 2026-12-24 · Accepted · Pluggable keyless open football sources + optional `football-data.org` v4
- **Context:** Paid sports data APIs are forbidden, and the platform must work out of the box without requiring API sign-up while still supporting an optional free-tier live league API.
- **Decision:** Implement `FootballCollector` Protocol with three keyless open sources — **OpenFootball** (`openfootball/football.json`, CC0-1.0), **StatsBomb Open Data** (`statsbomb/open-data`, Public Data User Agreement with attribution stored in metadata and `max_lineups` cap), and **TheSportsDB Free Tier** (`v1/json/123`, configurable override via `FAI_THESPORTSDB_API_KEY`) — plus an optional **football-data.org v4** collector enabled when `FAI_FOOTBALL_DATA_API_KEY` (`SecretStr`) is provided in `backend/.env`.
- **Consequences:** Works immediately with zero keys for matches, teams, players, lineup stats, and standings; adding a free `football-data.org` key unlocks full league standings and top scorers automatically. Auto-sync is disabled by default (`FAI_FOOTBALL_AUTO_SYNC_ENABLED=false`) to preserve local-first discipline.

## D-016 · 2026-12-24 · Accepted · Hardened outbound HTTP, secret redaction & upstream-only standings policy
- **Context:** Phase 3 introduces the first outbound internet requests and optional API keys, plus external media URLs (`badge_url` / `crest`) and incomplete free-tier datasets.
- **Decision:** Enforce HTTPS-only port-443 host allowlists per collector, `follow_redirects=False`, `trust_env=False`, `Accept-Encoding: identity` + streaming byte cap (blocks decompression bombs), wall-clock timeouts, strict JSON parsing (rejects `NaN`/`Infinity` and catches `RecursionError`), per-source sliding-window rate limiters, silenced `httpx`/`httpcore` loggers (`WARNING`), structural URL secret redaction, and HTTPS CDN host validation for `badge_url`. Store strictly upstream standings (no derived league tables from OpenFootball matches in Phase 3).
- **Consequences:** Strong SSRF, DoS, XSS, and credential-leak defenses; zero fabricated or tie-breaker-inaccurate standings (derived tables and analytics belong to Phase 4).

## D-017 · 2026-12-24 · Accepted · SQLite WAL + external-content FTS5 + local NumPy vectors (supersedes Phase 4 PG swap in D-012/D-014)
- **Context:** On the target 16 GB RAM Windows 11 Home machine (4.5–6.5 GB free in desktop use, RTX 3050 6 GB), neither PostgreSQL nor Docker is installed, `pgvector` requires MSVC builds or third-party Windows DLLs, a background PG service consumes permanent RAM, and Phase 5 plans a Tauri desktop app where a single embedded DB file is far cleaner. Python 3.13.6 already ships SQLite 3.50.4 with `FTS5=True` and `numpy 2.5.5`, and local corpus sizes (<100k docs) execute exact float64 cosine scans in <3 ms on the i5-12400F.
- **Decision:** Keep SQLite WAL (`data/football_ai.db`) with atomic `PRAGMA user_version` migrations (`SCHEMA_VERSION=2`), external-content trigger-maintained FTS5 (`rag_docs_fts`), standalone `rag_embeddings` with `CHECK` constraints, `video_match_links`, and `match_reports` behind backend-agnostic `IntelligenceRepository` and `KnowledgeIndex` Protocols (no SQLite `BLOB`/`norm` leakage in Protocol models). Defer PostgreSQL + `pgvector` to an optional future multi-user server profile.
- **Consequences:** Zero external database daemon RAM, zero UAC/installer friction, single-file Tauri packaging readiness, O(log N) FTS5 updates, and preserved Protocol seam for a future PostgreSQL + `pgvector` adapter.

## D-018 · 2026-12-24 · Accepted · CPU-only two-tier embeddings, SQL-first grounded RAG & two-layer reports
- **Context:** Under `OLLAMA_MAX_LOADED_MODELS=1` (D-004), calling Ollama for per-turn query embeddings would evict and reload `qwen3:1.7b` on every chat turn (+2.6 s OS-cache reload / +48 s cold load). Furthermore, ungrounded `qwen3:1.7b` hallucinates football facts, and Phase 2 CV outputs live in uncalibrated `image_normalized` coordinates with 2.0–8.6% broadcast ball recall and fragmented ByteTrack track IDs.
- **Decision:** Put local embeddings behind an `EmbeddingProvider` Protocol: **Tier 0 default (`trigram`)** combines deterministic SQL analytics + SQLite FTS5 BM25 + zero-download pure-NumPy signed word/char-trigram hashing (`min_similarity=0.22`), plus `none` (FTS5+SQL only); **Tier 1 optional (`onnx_cpu`, `[intel]` extra via `fastembed`)** uses CPU-only ONNX (`BAAI/bge-small-en-v1.5`, zero `torch`, `HF_HUB_OFFLINE=1` default). Enforce SQL-first two-stage retrieval + RRF, NFKC prompt-injection sanitization, randomized `<evidence_...>` delimiters isolated inside a `user` context message (never in `role: "system"`), deterministic pre-LLM abstention on missing evidence or forbidden CV metrics (possession %, km run, m/s, passes, xG), post-LLM citation/CV validation, and two-layer match reports (deterministic JSON + opt-in `llm_generated` narrative).
- **Consequences:** Zero VRAM overhead for retrieval, zero Ollama model thrashing, deterministic fast abstention (~1–2 ms) when data is missing or uncalibrated, and strictly honest `measured` / `computed` / `estimated` / `llm_generated` provenance across all Phase 4 APIs.

## D-019 · 2026-12-24 · Accepted · Official portable Node.js 22 LTS (`win-x64.zip`, SHA-256 verified)
- **Context:** Phase 5a introduces the Next.js TypeScript web dashboard without requiring an elevated Windows MSI installer (mirroring `D-005` for MinGit).
- **Decision:** Install official portable Node.js `v22.24.0` LTS (`node-v22.24.0-win-x64.zip`, verified against official `SHASUMS256.txt` SHA-256 `4263b6f719b291ceec663d4416100e745429f3981e76eb97d362409e635e3366`, bundling `npm 10.9.9`) into `%LOCALAPPDATA%\Programs\nodejs`, add it to the per-user `PATH`, and disable Next.js telemetry (`npx next telemetry disable`, `NEXT_TELEMETRY_DISABLED=1`).
- **Consequences:** Clean per-user Node 22 LTS runtime with zero UAC elevation and reproducible local builds/tests.

## D-020 · 2026-12-24 · Accepted · Next.js 15 dark-first tactical studio with loopback rewrite proxy & verified PNG Blob URLs (backend untouched)
- **Context:** The Phase 1–4 FastAPI backend enforces `TrustedHostMiddleware`, `Cross-Origin-Resource-Policy: same-origin`, `Origin`/`Sec-Fetch-Site` CSRF checks, 250 MB multipart video uploads, and up to 120 s Ollama cold-load latency, and must remain completely untouched in Phase 5a. Direct cross-origin `<img src="http://127.0.0.1:8000/...">` loads fail under `CORP: same-origin`, and Next.js rewrites set `changeOrigin: true` (overwriting upstream `Host`) and default `middlewareClientMaxBodySize` to 10 MB.
- **Decision:** Build `frontend/` on Next.js `15.5.31` (App Router, React 19, TypeScript strict, Tailwind CSS v4) with a dark-first pitch-emerald / slate tactical analytics aesthetic, zero external font/analytics calls, and same-origin `rewrites()` (`/health`, `/api/v1/:path*` → validated loopback `FAI_BACKEND_ORIGIN`) guarded by `has: [{ type: "header", key: "host", value: "(?:127\\.0\\.0\\.1|localhost)(?::\\d+)?" }]` (blocking DNS-rebinding GET bypasses without injecting extra query params), `proxyTimeout: 130_000`, and `middlewareClientMaxBodySize: "260mb"`. Fetch PNG heatmaps via `fetch()` with strict `image/png` MIME + 8-byte PNG magic-byte verification into `URL.createObjectURL` with `Promise.allSettled` / unmount `URL.revokeObjectURL` cleanup. Keep `'unsafe-inline'` in `script-src` CSP strictly for Next.js App Router hydration (`'unsafe-eval'` dev-only, zero `dangerouslySetInnerHTML`); track nonce-CSP and Next.js 16 upgrade for Phase 7 security hardening.
- **Consequences:** Zero backend edits, preserved `CORP: same-origin` and CSRF guarantees, 23.8 MB video uploads verified in ~0.53 s through the proxy, and full Tauri static-export / desktop shell readiness for Phase 5b.

## D-021 · 2026-12-25 · Accepted · Tauri v2 desktop shell, static query-param detail routes & Win32 Job Object backend supervision
- **Context:** Next.js 15 `output: "export"` cannot prerender unbounded runtime DB/UUID `[param]` routes without fragile SPA hacks, and bundling a second Next.js Node server would consume scarce RAM on the 16 GB Windows host. Meanwhile, Tauri v2 on Windows WebView2 serves bundled assets from `http://tauri.localhost`, FastAPI enforces `CORP: same-origin` + `TrustedHostMiddleware` + origin-checked CSRF, and a hard exit during a CV job could orphan a Python/CUDA worker subprocess on the RTX 3050. Additionally, a blocking synchronous `ReadFile` on a Windows anonymous `stdin` pipe deadlocks Uvicorn's `GetFileType`/`isatty` probes during startup.
- **Decision:**
  1. Migrate the 4 client detail routes to static `<Suspense>` query-param pages (`/videos/job?id=`, `/matches/detail?id=`, `/teams/detail?id=`, `/players/detail?id=`) built via `frontend/src/lib/routes.ts`, keeping dual-mode `next.config.ts` (`FAI_TAURI_BUILD=1` → `output: "export"` + `trailingSlash: true`; web mode keeps loopback `rewrites()`, `headers()`, and legacy `redirects()`).
  2. Add `"http://tauri.localhost"` and `"tauri://localhost"` to default `Settings.cors_origins` (enabling both managed auto-start and attach mode against manually started FastAPI) while keeping `TrustedHostMiddleware`, `CORP: same-origin` (heatmaps stay CORS `fetch()` → verified PNG `blob:` URLs), and external-origin `403` CSRF protection untouched.
  3. Supervise FastAPI in `frontend/src-tauri/src/backend.rs` via attach-or-spawn (`127.0.0.1:8000` `/health` + `CORP: same-origin` verification; spawns `backend/.venv/Scripts/python.exe -E -s -m app.desktop_runner` under `CREATE_NO_WINDOW`, never global Python 3.15). Graceful exit uses non-blocking Win32 `PeekNamedPipe` polling (`timeout_graceful_shutdown=3.0`) backed by a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) to guarantee zero orphaned Python/CUDA processes. Ollama remains strictly external (`127.0.0.1:11434`).
  4. Enforce zero-privilege Tauri capabilities (`permissions: []`, `withGlobalTauri: false`, `assetProtocol.enable: false`, no FS/shell/HTTP plugins), desktop CSP + security headers, strict `on_navigation` app-origin allowlisting (denying redirects without auto-opening), and rate-limited public-`https://` OS browser opening via `ShellExecuteW` in `on_new_window`.
- **Consequences:** Single ~9.2 MB native Windows desktop binary (`football-ai-desktop.exe`), identical web & desktop routing, verified zero-orphan shutdown, and transparent trade-off noting that default `http://tauri.localhost` CORS origin exists to support zero-config attach mode (revisit per-launch bearer tokens if multi-user/hardened packaging is added in Phase 7).

## D-022 · 2026-12-26 · Accepted · Isolated Live CV Worker, Framed Pipe IPC, 1-Slot Latest-Frame Drop & CORP-Safe SSE/JPEG Transport
- **Context:** Phase 6 adds real-time sampled live analysis (2–5 FPS) on the same 16 GB RAM / RTX 3050 6 GB Windows machine while keeping zero `torch` in FastAPI, zero orphaned Python/CUDA/FFmpeg processes on stop or Tauri exit, zero SQLite WAL churn over long runs, and full `CORP: same-origin` / CSP / CSRF compatibility across both `http://127.0.0.1:3000` (Next.js proxy with `proxyTimeout: 130_000`) and `http://tauri.localhost` (WebView2 CORS).
- **Decision:**
  1. **Isolated worker + in-worker OpenCV decode (`app.live.worker`):** Run live CV in a dedicated subprocess behind `app.state.gpu_limiter` (max 1 active session, fail-fast `409`/`429`, optional `llm_limiter`-coordinated Ollama unload) using OpenCV's in-process `CAP_FFMPEG`/`CAP_DSHOW` rather than spawning separate external `ffmpeg.exe` processes. Deliver startup config as a single JSON line on `stdin` (keeping stream URLs/tokens out of OS process listings) followed by `PeekNamedPipe` `"stop\n"`/EOF watching (`app/services/stdio.py`), and duplicate `fd 1` to a private binary-framed IPC pipe (`fd 1 -> fd 2`) so stray ML prints never corrupt packets.
  2. **Pure in-memory bounded state & O(1) drop pipeline:** Decouple capture from GPU inference via a 1-slot `LatestFrameMailbox` (dropping unread frames instead of queueing), bound online team clustering (`RollingTeamClassifier`, max 120 tracks × 12 samples, centroid-anchored CIELAB KMeans) and rolling metrics (`RollingLiveAnalytics`, max 600-frame sliding window, rolling `32×18` `image_normalized` grids), and skip per-frame SQLite writes to keep RAM flat and schema untouched.
  3. **Safe demo defaults & opt-in SSRF hardening (`app/live/sources.py`):** Default to real-time paced looping `file_replay` (`data/football1.mp4` or uploaded UUID, no arbitrary paths) and optional local `webcam` (`0..8`). Keep `stream_url` disabled by default (`FAI_LIVE_ALLOW_STREAM_URL=false`); when opted in, enforce scheme/parser-differential/optional-host-allowlist/DNS+IP SSRF checks (blocking metadata/link-local always and private/loopback unless `FAI_LIVE_ALLOW_PRIVATE_STREAMS=true`), `#EXTM3U` HLS sniffing & 64 KiB cap, redirect blocking, secret scrubbing, and 4K frame bounds. (Note: OpenCV/FFmpeg opens the URL natively after Python preflight; operators on untrusted networks should additionally configure `FAI_LIVE_STREAM_ALLOWED_HOSTS`.)
  4. **CORP/CSP-safe live transport (`/api/v1/live/*`):** Push telemetry via origin-checked SSE (`GET /events`, `110 s` graceful recycle below Next.js `130 s` `proxyTimeout`, cooperative `request_live_shutdown()` wakeup in `desktop_runner.py` for `<250 ms` teardown) with immediate `EventSource.CLOSED`/error polling fallback, and fetch annotated JPEGs via CORS `fetch()` (`GET /frame`) verified by `image/jpeg` + SOI magic bytes (`0xFF 0xD8 0xFF`, `<= 512 KiB`) into leak-free Blob URLs — requiring zero WebSocket or CSP relaxations and keeping `CORP: same-origin` intact.
- **Consequences:** Verified `~2.91` effective FPS @ `3.0` target (`~20–23 ms` warm YOLO11n latency, `40.3 MB` peak Torch VRAM, `~77 MB` FastAPI RSS), smooth 30 s replay loop wrap with flat RAM, and `1.39 s` mid-stream Tauri `WM_CLOSE` teardown with zero orphaned processes.
