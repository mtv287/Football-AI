# Tasks

## Phase 1 — Environment & Foundation (Completed)
- [x] Inspect machine hardware (CPU, RAM, RTX 3050 6 GB, driver, disk space)
- [x] Inspect repository and ECC v2.2.3 capabilities (skills, agents, rules)
- [x] Install Git (MinGit 2.56.1.2, SHA-256 verified) and initialize repository
- [x] Create Python 3.13 virtual environment (`backend/.venv`)
- [x] Install PyTorch `2.16.0+cu132` + `torchvision` and verify CUDA FP16 (`scripts/verify_env.py`)
- [x] Install Ultralytics + OpenCV, disable Ultralytics telemetry, benchmark `yolo11n.pt` & `yolo26n.pt` on GPU (`scripts/bench_yolo.py`)
- [x] Install Ollama (`0.40.25`), configure `OLLAMA_MODELS=F:\AI\ollama-models`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, pull `qwen3:1.7b`
- [x] Benchmark `qwen3:1.7b` local inference and VRAM unload (`scripts/bench_llm.py`)
- [x] Build FastAPI backend with TDD: `/health`, `/api/v1/system/diagnostics`, `/api/v1/chat`, bounded FIFO limiter, NVML/psutil monitors, Ollama client
- [x] Run `python-reviewer` and `security-reviewer` agents; fix all HIGH and MEDIUM findings
- [x] Run full unit + live integration test suite (74 passed, 97% coverage, 0 warnings) and live HTTP checks (including live 503 when Ollama is stopped)
- [x] Complete all 8 project documentation files and create Phase 1 Git checkpoint

## Phase 2 — Computer Vision (Completed)
- [x] Inspect & benchmark user sample clip (`data/football1.mp4`: 1920x1080 H.264 60 fps, 30.02 s, 23.8 MB) across `yolo11n.pt` (640/960/1280) & `yolo26n.pt` (640)
- [x] Design modular Video Processing, CV Engine, and SQLite WAL Repository architecture (`architect` review)
- [x] Implement SQLite WAL storage layer + `AnalysisRepository` Protocol (`db.py`, `repository.py`) with composite FKs, CHECK constraints, indexes, and atomic chunk commits
- [x] Implement streaming video upload (`storage.py`: UUID naming, magic-byte check, size cap), `ffprobe` validator (`probe.py`), and `grab()` chunked sampler (`sampler.py`)
- [x] Implement YOLO Nano + player-only ByteTrack + raw ball preservation (`pipeline.py`), HSV-masked CIELAB KMeans team classifier (`team.py`), and OpenCV density heatmaps (`heatmap.py`)
- [x] Implement isolated CV worker subprocess (`worker.py`) + async `JobManager` (`jobs.py`) coordinated with `gpu_limiter`, `llm_limiter`, and `OllamaClient.unload()`
- [x] Expose Phase 2 REST endpoints (`/api/v1/videos`, `/api/v1/jobs`, paginated results, JSON & PNG heatmaps) + localhost cross-site POST CSRF guard
- [x] Run live end-to-end GPU test & full benchmark (`scripts/bench_cv_pipeline.py`) on `data/football1.mp4` + visually verify rendered heatmap PNGs
- [x] Complete parallel `python-reviewer`, `database-reviewer`, and `security-reviewer` reviews; fix all HIGH & MEDIUM findings and re-verify (119 passed, 87% coverage, `ruff` clean)

## Phase 3 — Football Data (Completed)
- [x] Keep SQLite WAL behind `FootballDataRepository` Protocol (`football_models.py`, `football_writers.py`, `football_repo.py`) and add normalized football schema (`leagues`, `teams`, `league_teams`, `players`, `matches`, `standings`, `player_stats`, `data_sync_runs`) with FKs, `CHECK`/`json_valid` constraints, and aligned composite indexes
- [x] Build hardened outbound HTTP client (`football/http.py`: HTTPS port-443 host allowlist, `Accept-Encoding: identity`, streaming size cap, wall-clock timeout, sliding-window rate limiter, `429`/`503` backoff, strict JSON, secret redaction) and pure normalizers (`football/normalize.py`)
- [x] Build 4 pluggable collectors (`football/collectors/`): OpenFootball (CC0), StatsBomb Open Data (with attribution), TheSportsDB free tier (`key=123`), and optional `football-data.org` v4 reading `FAI_FOOTBALL_DATA_API_KEY` (`SecretStr`) from `backend/.env`
- [x] Build async `FootballSyncManager` (`football/sync.py`) behind independent `football_sync` limiter with atomic sync-run + bundle completion, stale-run recovery, and opt-in periodic refresh (off by default)
- [x] Expose Football Data REST API (`api/football.py`: sources, sync/runs, paginated leagues/standings/teams/players/stats/matches) and wire `queues.football_sync` into system diagnostics
- [x] Complete parallel `python-reviewer`, `database-reviewer`, and `security-reviewer` reviews; fix all HIGH & actionable MEDIUM findings and re-verify (148 unit + 3 live football integration passed, 86% coverage, `ruff` clean)

## Phase 4 — Football Intelligence Engine (Completed)
- [x] Evaluate storage & vector options for 16 GB RAM / RTX 3050 6 GB Windows machine (`architect` review → `D-017` SQLite WAL + external-content FTS5 + local CPU vectors behind Protocols; `D-018` CPU-only two-tier embeddings avoiding Ollama VRAM thrashing)
- [x] Add atomic `PRAGMA user_version` migrations (`db.py`, `SCHEMA_VERSION=2`), `video_match_links`, `match_reports`, `rag_docs` (with `away_team_id`), trigger-maintained `rag_docs_fts`, parent-delete cleanup triggers, and `rag_embeddings` behind `IntelligenceRepository` & `KnowledgeIndex` Protocols
- [x] Build deterministic Football Statistics Engine (`intelligence/football_stats.py`: knockout-safe computed standings, team analytics/form/HT-FT, same-source H2H, scope-isolated NULL-safe player summaries)
- [x] Build honest streaming CV Tactical Analytics (`intelligence/cv_analytics.py`: `measured` telemetry, `estimated` `image_normalized` spatial/separation/cut-spike metrics, aspect-adjusted ball proximity gated on `ball_detection_ratio >= 0.15`, explicit unavailable-metric disclosures)
- [x] Build CPU-only `EmbeddingProvider` Protocol (`intelligence/embeddings.py`: Tier 0 pure-NumPy trigram default, `none`, optional Tier 1 CPU ONNX `[intel]` extra via `fastembed`, zero `torch`)
- [x] Build thread-safe delta `KnowledgeIndexer` (`rag_indexer.py`) and SQL-first + FTS5/Vector RRF `HybridRetriever` (`rag.py`) with NFKC prompt-injection sanitization and similarity floors
- [x] Build `GroundedChatService` (`grounding.py`: conservative `num_ctx` token budgeter, randomized `<evidence_...>` user-context isolation, pre-LLM abstention, post-LLM citation & CV claim checks) and two-layer `MatchReportService` (`reports.py`)
- [x] Expose `/api/v1/intelligence/*` REST APIs, backward-compatible `grounding=true` opt-in on `/api/v1/chat`, streaming ASGI body-size middleware (chunked 413 guard), expanded CORS (`PUT`/`DELETE`), and `/api/v1/system/diagnostics` intelligence status
- [x] Run parallel `python-reviewer`, `database-reviewer`, and `security-reviewer` reviews; fix all CRITICAL, HIGH, and actionable MEDIUM findings and verify unit + 33-case golden eval suite + live OpenFootball/GPU-CV/Qwen3 integration

## Phase 5a — Web Tactical Analytics Studio (Completed)
- [x] Install official portable Node.js `v22.24.0` LTS (`win-x64.zip`, SHA-256 verified) into `%LOCALAPPDATA%\Programs\nodejs`, add to User PATH (`D-019`), and disable Next.js telemetry
- [x] Scaffold `frontend/` with Next.js 15.5.31 (App Router, React 19, TypeScript strict, Tailwind CSS v4), dark-first pitch-emerald / slate studio theme, Vitest + React Testing Library, and hardened loopback rewrite proxy (`D-020`, DNS-rebinding Host guard, 260 MB upload ceiling, 130 s proxy timeout, CSP/CORP/COOP/XFO headers) with `backend/` completely untouched
- [x] Build strict typed API client (`src/lib/api.ts`), domain contracts (`src/lib/types.ts`), pure formatters/URL guards/citation tokenizer (`src/lib/format.ts`), and visibility-aware polling hook (`src/lib/use-polling.ts`) with TDD unit tests
- [x] Build AppShell + live GPU/Ollama/RAG TelemetryStrip, Command Center (`/`), System Diagnostics (`/system`), and Video & CV Lab (`/videos`, `/videos/jobs/[jobId]`) with XHR upload progress/cancel, verified PNG-magic-byte Blob URL + JSON grid `HeatmapViewer`, honest `CVTacticalPanel`, and `MatchLinkPanel`
- [x] Build Football Data Hub (`/football`: 4 pluggable sources, sync runs, upstream vs computed standings, matches browser), Match Center (`/matches/[matchId]`), Team Analytics + H2H (`/teams/[teamId]`), Player Directory & NULL-safe Scoped Stats (`/players`, `/players/[playerId]`), Two-Layer Reports & Hybrid Knowledge Search (`/reports`), and Grounded RAG / General Qwen3 Chat Studio (`/chat`)
- [x] Run parallel `typescript-reviewer` and `security-reviewer` audits; fix all HIGH, MEDIUM, and actionable LOW findings (Blob leak guard, DNS-rebinding Host rewrite guard, strict PNG magic-byte verification, `AbortController` race guards, error boundaries, `ChatStudio` modular split)
- [x] Verify 33/33 Vitest tests (91.9% lines / 82.9% functions), `tsc --noEmit`, `eslint .` (0 errors/0 warnings), production `next build`, live 10-step proxy + 23.8 MB upload + RTX 3050 GPU CV + OpenFootball sync E2E script, and live browser UI audit across 5 routes (0 console errors)

## Phase 5b — Tauri v2 Desktop Shell (Completed)
- [x] Inspect Windows Tauri v2 prerequisites (`rustc`/`cargo` `1.100.0`, MSVC Build Tools 2026 + Windows SDK, WebView2 `159.0.4402.78`, Node `22.24.0` / npm `10.9.9`, `backend/.venv` Python `3.13.6`) and install `@tauri-apps/cli` `2.13.1`
- [x] Update backend default `cors_origins` for `http://tauri.localhost` / `tauri://localhost` (preserving `CORP: same-origin`, `TrustedHostMiddleware`, and external-origin `403` CSRF) and add `backend/app/desktop_runner.py` with non-blocking Windows `PeekNamedPipe` stdin-EOF graceful shutdown (`timeout_graceful_shutdown=3.0`, `use_colors=False`, `proxy_headers=False`)
- [x] Migrate `jobs/[jobId]`, `matches/[matchId]`, `teams/[teamId]`, and `players/[playerId]` to `<Suspense>`-wrapped static query-param pages (`/videos/job?id=`, `/matches/detail?id=`, `/teams/detail?id=`, `/players/detail?id=`) with `src/lib/routes.ts`, clean `key`-remounted state isolation, `NEXT_PUBLIC_API_BASE_URL` loopback validation, and dual-mode `next.config.ts` + `scripts/build-desktop.mjs` (`output: "export"` + `trailingSlash: true`)
- [x] Scaffold `frontend/src-tauri/` with zero-privilege `capabilities/default.json` (`permissions: []`), hardened CSP & desktop headers, `on_navigation` app-origin guard, rate-limited public-`https://` `on_new_window` OS browser launcher (`ShellExecuteW`), attach-or-spawn `BackendManager` (`backend/.venv` `-E -s`, exe-anchored discovery, `CREATE_NO_WINDOW`), and Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`)
- [x] Run parallel `security-reviewer`, `python-reviewer`, `typescript-reviewer`, and `code-reviewer` audits; resolve all HIGH, MEDIUM, and actionable LOW findings (including Windows `stdin` pipe kernel deadlock and `\\?\` verbatim path stripping)
- [x] Verify all suites & live desktop smoke tests: `225` backend unit tests (86% coverage, `ruff` clean), `41` frontend Vitest tests (93.8% lines / 84.0% funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8` Rust unit tests (`cargo clippy --all-targets -- -D warnings`, `cargo fmt --check`), release `football-ai-desktop.exe` build, and live auto-start (zero orphaned Python/CUDA processes, valid CORS/CORP/heatmap PNG) + attach-mode smoke tests

## Phase 6 — Live Stream Ingestion & Real-Time Sampled Analysis (Completed)
- [x] Add `FAI_LIVE_*` settings (`backend/app/config.py`, `.env.example`), shared dependency-free Win32 `PeekNamedPipe` stdio helper (`backend/app/services/stdio.py`), and `YoloByteTrackAnalyzer.reset_tracker()` (`backend/app/cv/pipeline.py`)
- [x] Implement safe live source validation & SSRF hardening (`backend/app/live/sources.py`: paced looping `file_replay` on `data/football1.mp4` or uploaded UUID, `webcam` `0..8`, opt-in `stream_url` with DNS/IP SSRF blocklist, parser-differential check, `#EXTM3U` HLS inspection, redirect blocking, credential redaction, and 4K resolution cap)
- [x] Implement bounded online `RollingTeamClassifier` and `RollingLiveAnalytics` (`backend/app/live/analytics.py`: O(1) sliding window, centroid-anchored CIELAB KMeans, `measured`/`estimated`/`image_normalized`, `ball_detection_ratio >= 0.15` & `>= 3` gating, rolling `32×18` density heatmaps, unavailable-metric disclosures)
- [x] Implement isolated live worker subprocess (`backend/app/live/worker.py`, `ipc.py`, `lifecycle.py`) with `stdin` JSON config + `PeekNamedPipe` stop watch, `stdout`-isolated binary-framed IPC, 1-slot `LatestFrameMailbox`, and annotated JPEG preview encoder
- [x] Implement in-memory `LiveSessionManager` (`backend/app/live/manager.py`) behind `gpu_limiter` (max 1 session, serialized stop, optional Ollama unload) and `/api/v1/live/*` REST/SSE endpoints (`backend/app/api/live.py`, wired into `main.py`, `desktop_runner.py`, and `/api/v1/system/diagnostics`)
- [x] Build statically exportable `/live` Live Studio UI (`frontend/src/app/live/page.tsx`, `use-live-session.ts`, `LiveControlPanel`, `LivePreviewViewport`, `LiveMetricsPanel`), link from `AppShell` + `TelemetryStrip`, and add full EN/VI/JA i18n
- [x] Run parallel `python-reviewer`, `typescript-reviewer`, and `security-reviewer` audits; resolve all CRITICAL, HIGH, MEDIUM, and actionable LOW findings (serialized worker stop, `gpu_limiter` leak guard, SSE slot cleanup & origin check, non-self-aborting frame/heatmap fetches, `EventSource.CLOSED` polling fallback, HLS/SSRF hardening)
- [x] Verify all suites & live hardware/desktop tests: `268` backend unit tests (`ruff` clean) + live RTX 3050 GPU `test_live_stream.py`, `45/45` frontend Vitest tests (93.1% lines / 85.0% funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8/8` Rust tests (`clippy`/`fmt` clean) + release `football-ai-desktop.exe`, and live `file_replay` loop-wrap + mid-stream Tauri `WM_CLOSE` verification (`1.39 s` exit, zero orphaned Python/CUDA/FFmpeg processes)

## Phase 7 — Optimization, Security Hardening, Packaging & Release (`v1.0.0`, Completed)
- [x] Profile real bottlenecks & multi-client queue contention (`scripts/bench_phase7_profile.py` on read-only 10 MB WAL copy / 793 RAG docs, all 4 SQLite query plans indexed, `5×200 / 3×429` backpressure, `1.55 MB` `frontend/out/`) — confirmed no premature rewrite needed
- [x] Run dependency & secret audits: `pip-audit` (`setuptools 78.1.0 → 84.2.1`, `torch 2.16.0+cu132` preserved + `verify_env.py` OK, `pillow` `CVE-2026-137940` documented), `npm audit` (build/dev-only advisories documented in `D-023`), Rust `fmt`/`test`/`clippy`, and git tree/history secret scan (0 leaks); add `dist/` to `.gitignore`
- [x] Bump all 5 release manifests (+ `package-lock.json`) to `1.0.0` and preserve Tactical Press Room UI, 1–30 FPS presets, Discord-style `PrintWindow` screen capture, and generic `README.md`
- [x] Implement manual, opt-in GitHub Releases update checker (`backend/app/services/update_checker.py`, `POST /api/v1/system/updates/check`, `config.py` validators, `main.py` lifecycle, `/system` UI with EN/VI/JA i18n, unit + Vitest suites)
- [x] Create hardened release script (`scripts/build_release.ps1` with `-OutDir` containment, stale NSIS cleanup, manifest checks, secret/runtime staging guardrail, and UTF-8 `SHA256SUMS.txt`) and build `FOOTBALL AI_1.0.0_x64-setup.exe` (`2.28 MB`) + `football-ai-desktop.exe` (`8.77 MB`)
- [x] Write `DEMO_SCRIPT.md` (5-min checklist, 8–10 min live script, honest limitations & AGPL-3.0 licensing summary) and update all docs (`ARCHITECTURE.md`, `ROADMAP.md`, `TASKS.md`, `DECISIONS.md` `D-023`, `HARDWARE_PROFILE.md`, `TESTING.md`, `CHANGELOG.md`, `README.md`)
- [x] Resolve parallel `security-reviewer` & `code-reviewer` findings (SemVer 2.0.0, dot-segment-proof GitHub URL pinning, wall-clock timeout/`Content-Encoding`/queue cap, no transient error caching, stale UI clearing + `AbortController`)
- [x] Verify all suites & live desktop binary smoke tests: `310` backend unit tests (`80%` branch cov, `ruff` clean), `48/48` frontend Vitest (`92.6%` lines / `83.6%` funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8/8` Rust unit tests (`clippy`/`fmt` clean), auto-start (`v1.0.0`, CSRF `403`, live GitHub `no_releases`, `0` orphans) + attach-mode smoke tests PASS
