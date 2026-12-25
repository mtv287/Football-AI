# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Environment & foundation: CUDA, YOLO, Ollama/Qwen, FastAPI, health, diagnostics, chat, tests | **Completed (2026-12-23)** |
| 2 | Computer vision: detection pipeline, players/ball, ByteTrack, team classification, video upload, results storage, heatmaps | **Completed (2026-12-24)** |
| 3 | Football data: SQLite WAL behind `FootballDataRepository` Protocol, pluggable keyless collectors (OpenFootball, StatsBomb Open Data, TheSportsDB free tier) + optional `football-data.org` v4, normalizers with provenance, async sync manager, REST APIs | **Completed (2026-12-24)** |
| 4 | Football intelligence: SQLite WAL + external-content FTS5 + CPU local vectors (`D-017`/`D-018`), football statistics engine, honest CV tactical analytics, job-to-match links, SQL-first hybrid RAG, grounded chatbot with abstention/citations, two-layer match reports | **Completed (2026-12-24)** |
| 5a | Web studio: Next.js 15 App Router TypeScript dark-first tactical analytics studio, loopback rewrite proxy, Blob PNG/JSON heatmaps, video upload/CV lab, football data/standings/matches/teams/players, reports & search, grounded RAG chat, system telemetry, Vitest UI suite | **Completed (2026-12-24)** |
| 5b | Desktop shell: Tauri v2 Windows desktop app (`football-ai-desktop.exe`), static query-param export, zero-privilege capabilities, attach-or-spawn FastAPI supervisor with Win32 Job Object & PeekNamedPipe graceful exit | **Completed (2026-12-25)** |
| 6 | Live analysis: stream ingestion, real-time sampling, incremental stats, live dashboard | Not started |
| 7 | Optimization & release: performance, queue, security review, multi-user tests, packaging | Not started |

## Phase 1 acceptance criteria
- [x] CUDA works (`torch 2.16.0+cu132`, FP16 1024x1024 matmul 0.19–0.23 ms on RTX 3050)
- [x] YOLO inference works (`yolo11n.pt` 14.92 ms / 67.0 FPS equiv., `yolo26n.pt` 16.18 ms / 61.8 FPS equiv., 40–41 MB peak Torch VRAM, persons detected)
- [x] Qwen inference works (`qwen3:1.7b` via Ollama 0.40.25, 103.2 tok/s warm mean, 1,398 MiB model VRAM, `keep_alive=0` verified to free VRAM)
- [x] Backend starts (`uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000`, `GET /health` → 200)
- [x] Chat API works (`POST /api/v1/chat` live 200 with Qwen reply at 106.2 tok/s warm; live 503 verified when Ollama is stopped)
- [x] System diagnostics work (`GET /api/v1/system/diagnostics` matches `nvidia-smi` GPU/free VRAM/utilization/temp; reports Ollama up/down and running models)
- [x] Automated tests pass (74 passed: 72 unit + 2 live integration, 97% coverage, `ruff` clean)

## Phase 2 acceptance criteria (verified on `data/football1.mp4`)
- [x] Video upload + streaming SHA-256 + magic-byte + `ffprobe` container/codec/geometry validation (`POST /api/v1/videos`)
- [x] Chunked sequential 2–5 FPS frame sampling (`cv2.VideoCapture.grab()`)
- [x] Player & ball detection (`yolo11n.pt`, FP16, batch=1, `40.3–51.8 MB` peak Torch VRAM; decoupled player-only ByteTrack so fast-moving balls are not dropped)
- [x] Multi-object player tracking via ByteTrack (`lap`, persistent across chunks)
- [x] Jersey-color team classification (HSV grass mask + CIELAB KMeans `k=2`, outlier handling → `team_0` / `team_1` / `unknown`, tagged `estimated`)
- [x] Atomic SQLite WAL persistence behind `AnalysisRepository` Protocol (`videos`, `analysis_jobs`, `tracks`, `detections`, `heatmaps`)
- [x] Spatial heatmaps (`all_players`, `team_0`, `team_1`, `ball`) served as JSON and OpenCV-rendered PNG
- [x] Isolated CV worker subprocess behind single-GPU limiter + optional Ollama unload (`keep_alive=0`); FastAPI never imports `torch`
- [x] Automated tests pass (119 passed: 118 unit + 1 live GPU integration on `football1.mp4`, 87% coverage, `ruff` clean)

## Phase 3 acceptance criteria (verified live against keyless sources)
- [x] Normalized football schema in SQLite WAL behind `FootballDataRepository` Protocol (`leagues`, `teams`, `league_teams`, `players`, `matches`, `standings`, `player_stats`, `data_sync_runs`) with FKs, `CHECK`/`json_valid` constraints, aligned composite indexes, `NULLS LAST`, and single-snapshot pagination
- [x] Pluggable `FootballCollector` Protocol + 3 keyless open collectors (OpenFootball CC0, StatsBomb Open Data with attribution, TheSportsDB free tier `key=123`) + optional `football-data.org` v4 collector reading `FAI_FOOTBALL_DATA_API_KEY` from `backend/.env` (`SecretStr`)
- [x] Hardened outbound HTTP client (HTTPS port-443 host allowlist, `Accept-Encoding: identity`, streaming size cap, wall-clock timeout, sliding-window rate limiter, `429`/`503` backoff, strict JSON, secret redaction, silenced `httpx`/`httpcore` loggers)
- [x] Strict provenance (`source_name`, `source_url`, `retrieved_at`) on every persisted entity; upstream-only standings (zero invented stats)
- [x] Async `FootballSyncManager` behind independent `football_sync` limiter (zero GPU impact) with atomic sync-run + bundle commit, stale-run recovery, opt-in auto-sync (off by default), and clean shutdown
- [x] Football Data REST APIs (`/api/v1/football/sources`, `/sync`, `/sync/runs`, `/leagues`, `/leagues/{id}/standings`, `/teams`, `/teams/{id}`, `/players`, `/players/{id}/stats`, `/matches`, `/matches/{id}`)
- [x] Automated tests pass (148 unit + 3 live keyless football integration = 151 passed, 86% branch coverage, `ruff` clean)

## Phase 4 acceptance criteria (verified live with OpenFootball + GPU CV + Qwen3 1.7B)
- [x] SQLite WAL + atomic `PRAGMA user_version` migrations (`SCHEMA_VERSION=2`), external-content trigger-maintained FTS5 (`rag_docs_fts`), `rag_embeddings` with `CHECK` constraints, `video_match_links`, and `match_reports` behind PG-portable `IntelligenceRepository` & `KnowledgeIndex` Protocols (`D-017`)
- [x] Deterministic football statistics engine (`computed`): derived league standings (knockout-excluded + upstream diff), team form/streaks/home-away/HT-FT splits, same-source H2H, scope-isolated NULL-safe player summaries
- [x] Honest CV tactical analytics (`measured` + `estimated`, `image_normalized`): chunk-streamed detection aggregation, per-frame team detection share & spatial centroids/spread, inter-team separation, observed-frame cut spikes, aspect-adjusted ball proximity gated on `ball_detection_ratio >= 0.15`, and explicit unavailable-metric disclosures
- [x] CPU-only two-tier local embeddings (`D-018`, zero VRAM / zero `torch`): Tier 0 default pure-NumPy trigram hashing + FTS5 BM25 + SQL-first RRF; Tier 1 optional CPU ONNX (`fastembed`, `[intel]` extra)
- [x] Hardened grounded RAG chatbot (`POST /api/v1/intelligence/chat` + backward-compatible `grounding=true` on `POST /api/v1/chat`): NFKC prompt-injection sanitizer, randomized `<evidence_...>` user-context isolation, conservative `num_ctx` token budgeter, deterministic pre-LLM abstention (missing evidence & forbidden CV metrics), and post-LLM citation/CV claim validation
- [x] Two-layer match/CV reports (`match`, `cv_clip`, `combined`): instant deterministic structured JSON + SHA-256 fingerprint + opt-in low-temperature `llm_generated` narrative (never clobbers ready narratives on transient LLM outage)
- [x] Automated tests pass (unit + 33-case golden RAG/abstention/injection eval suite + live OpenFootball/GPU-CV/Qwen3 integration, ≥85% branch coverage, `ruff` clean, zero `torch` in FastAPI)

## Phase 5a acceptance criteria (verified live against FastAPI + RTX 3050 GPU + browser)
- [x] Official portable Node.js `v22.24.0` LTS installed (`win-x64.zip`, SHA-256 verified) in `%LOCALAPPDATA%\Programs\nodejs` and added to User PATH (`D-019`)
- [x] Backend 100% untouched (`git status backend/` clean); Next.js 15 loopback rewrite proxy (`/health`, `/api/v1/:path*`) hardened with `type: "header"` `Host` DNS-rebinding guard (`404` on non-loopback Host), `proxyTimeout: 130_000`, `middlewareClientMaxBodySize: "260mb"`, and CSP/CORP/COOP/XFO security headers (`D-020`)
- [x] Dark-first pitch-emerald / slate tactical analytics studio across all 11 App Router routes (`/`, `/videos`, `/videos/jobs/[jobId]`, `/football`, `/matches/[matchId]`, `/teams/[teamId]`, `/players`, `/players/[playerId]`, `/reports`, `/chat`, `/system`) with strict provenance badges (`measured` / `computed` / `estimated` / `llm_generated` / `abstained`) and zero external fonts/telemetry
- [x] Video upload (`23.8 MB` `football1.mp4` verified in `0.53s` through proxy), CV job config/polling, verified PNG-magic-byte Blob URL + interactive JSON grid heatmaps (with leak-free `URL.revokeObjectURL`), honest CV tactical & unavailable-metric disclosures, and user-confirmed job-to-match linking
- [x] Football Data Hub (4 collectors, sync polling, RAG index rebuild, upstream vs computed standings toggle), Match Center, Team Analytics + H2H, Player Directory + NULL-safe scoped stats, Two-Layer Reports + Hybrid Knowledge Search, and Grounded RAG / General Qwen3 Chat with inline clickable `[E#]` citations and deterministic abstention banner
- [x] Automated frontend quality gates pass: 33/33 Vitest + React Testing Library tests (91.9% lines / 82.9% funcs), `tsc --noEmit` clean, `eslint .` 0 errors/0 warnings, `next build` clean, parallel `typescript-reviewer` & `security-reviewer` findings resolved, and live browser inspection across 5 routes with 0 console errors

## Phase 5b acceptance criteria (verified live with release `football-ai-desktop.exe`)
- [x] `@tauri-apps/cli` `2.13.1` installed in `frontend/` and compiled with existing Rust `1.100.0`, MSVC Build Tools 2026, and WebView2 Runtime `159.0.4402.78`
- [x] Migrated all 4 dynamic detail routes to `<Suspense>`-wrapped static query-param pages (`/videos/job?id=`, `/matches/detail?id=`, `/teams/detail?id=`, `/players/detail?id=`) via `src/lib/routes.ts` with clean `key`-remounted state isolation; dual-mode `next.config.ts` preserves web dev/server rewrites, headers, and legacy redirects while `npm run build:desktop` exports cleanly to `frontend/out/` (`D-021`)
- [x] API & heatmap PNG transport from `http://tauri.localhost` verified with `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000` (strictly validated loopback-only), `CORP: same-origin` untouched (`fetchHeatmapBlobUrl` PNG magic-byte Blob URLs), `TrustedHostMiddleware` intact (`400` on untrusted Host), and cross-site CSRF intact (`403` on evil/`null` origins)
- [x] Local FastAPI lifecycle (`frontend/src-tauri/src/backend.rs` + `backend/app/desktop_runner.py`): attaches safely if FOOTBALL AI is already healthy on `127.0.0.1:8000` (leaving it running on exit), rejects foreign listeners on port `8000`, otherwise spawns `backend/.venv/Scripts/python.exe -E -s -m app.desktop_runner` under `CREATE_NO_WINDOW` with Win32 `PeekNamedPipe` graceful shutdown (`timeout_graceful_shutdown=3.0`) + Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) ensuring zero orphaned Python/CUDA processes; Ollama remains strictly external (`127.0.0.1:11434`)
- [x] Zero-privilege desktop security: `capabilities/default.json` (`permissions: []`, zero FS/shell/HTTP plugins), `withGlobalTauri: false`, `assetProtocol.enable: false`, desktop CSP + security headers, strict `on_navigation` app-origin allowlist, and rate-limited public-`https://` OS browser opening via `ShellExecuteW` in `on_new_window`
- [x] Automated & live gates pass after parallel security/Python/TypeScript/Rust reviews: backend `225` unit tests (86% branch coverage, `ruff` clean), frontend `41/41` Vitest tests (93.8% lines / 84.0% funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), Rust `8/8` unit tests + `cargo clippy --all-targets -- -D warnings` + `cargo fmt --check`, release `football-ai-desktop.exe` (9.17 MB) built cleanly, and live auto-start + attach-mode smoke tests verified 100% pass with zero orphaned processes
