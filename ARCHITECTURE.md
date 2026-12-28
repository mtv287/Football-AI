# Architecture

## Principles
- **Local-first:** every inference runs on the local GPU/CPU. The Internet is used only for football data (Phase 3+).
- **Single-GPU discipline:** at most one heavy GPU job at a time, enforced in code (limiters) and in Ollama (`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`).
- **The LLM interprets, CV measures:** a text-only LLM never "watches" video. The CV pipeline produces structured data, which is passed to the LLM. Outputs are tagged as `measured`, `estimated` or `llm_generated`.
- **Independent modules with clear interfaces.** The API layer depends on protocols (e.g. `LLMClient`), not concrete classes.
- **Bound to 127.0.0.1.** Nothing is exposed publicly.

## Phase 1–7 component view
```mermaid
flowchart LR
    subgraph Desktop["Tauri v2 Desktop Shell (Windows WebView2, http://tauri.localhost)"]
        TW["Native Window (zero FS/shell/HTTP perms, on_navigation guard, public HTTPS on_new_window)"]
        BM["BackendManager (attach-or-spawn venv Python -E -s, Win32 Job Object KILL_ON_JOB_CLOSE)"]
    end
    subgraph Client["Next.js 15 Tactical Studio (Web 127.0.0.1:3000 OR Static Export frontend/out)"]
        UI["App Router UI (Liquid Glass + EN/VI/JA i18n, 12 static routes, /live SSE + Blob JPEG/PNG)"]
        PX["Next.js Loopback Rewrite Proxy (Web mode only: Host guard, 260MB body limit, 130s timeout)"]
    end
    subgraph Backend["FastAPI (127.0.0.1:8000, zero torch)"]
        DR["desktop_runner.py (PeekNamedPipe stdin EOF graceful shutdown, 3s ceiling)"]
        MW["Middleware: TrustedHost, CORS (+tauri.localhost), StreamingBodyLimit, cross-site CSRF, headers"]
        H["/health"]
        D["/api/v1/system/diagnostics"]
        C["/api/v1/chat (optional grounding)"]
        V["/api/v1/videos & /api/v1/jobs"]
        LV["/api/v1/live/* (sources, status, start/stop, SSE events, JPEG frame, rolling heatmaps)"]
        F["/api/v1/football/*"]
        I["/api/v1/intelligence/* (stats, CV tactics, links, RAG, chat, reports)"]
        L["ConcurrencyLimiters: llm (1+4), gpu (1+8), football_sync (1+4), rag_index (1+1)"]
        JM["JobManager + SubprocessCVRunner"]
        LM["LiveSessionManager + SubprocessLiveRunner (in-memory bounded state, max 1 session)"]
        FS["FootballSyncManager + 4 Pluggable Collectors"]
        IE["Intelligence Engine: Stats + CV Analytics + Hybrid RAG + Reports"]
        EMB["CPU EmbeddingProvider (Tier 0 Trigram / Tier 1 ONNX)"]
        OC["OllamaClient (httpx, trust_env=False)"]
        REPO["SQLite WAL + FTS5 + Local Vectors (Analysis, Football, Intelligence, KnowledgeIndex)"]
        SM["system_monitor (psutil)"]
        GM["gpu_monitor (NVML)"]
    end
    subgraph Workers["Isolated GPU Processes"]
        O["Ollama 127.0.0.1:11434 / qwen3:1.7b (always external)"]
        W["python -m app.cv.worker (Batch YOLO11n + ByteTrack + Teams + Heatmaps)"]
        LW["python -m app.live.worker (1-slot mailbox, 2-5 FPS YOLO11n + Rolling Teams/Heatmaps, Framed IPC)"]
        G["RTX 3050 6 GB"]
    end
    subgraph Upstream["Permitted Free Football Sources (HTTPS allowlisted)"]
        OF["OpenFootball (CC0) / StatsBomb Open Data / TheSportsDB (key 123)"]
        FD["football-data.org v4 (optional FAI_FOOTBALL_DATA_API_KEY)"]
    end
    TW --> UI
    TW --> BM --> DR --> MW
    UI --> PX --> MW --> H
    UI -. "Desktop CORS fetch/SSE" .-> MW
    MW --> D --> SM
    D --> GM --> G
    D --> OC
    MW --> C --> L --> OC --> O --> G
    C --> IE
    MW --> I --> IE --> REPO
    IE --> EMB
    IE --> L
    MW --> V --> REPO
    V --> JM --> L
    JM --> OC
    JM --> W --> G
    W --> REPO
    MW --> LV --> LM --> L
    LM --> OC
    LM --> LW --> G
    MW --> F --> REPO
    F --> FS --> L
    FS --> REPO
    FS --> OF
    FS --> FD
```

## Backend layout (`backend/app`)
| Module | Responsibility |
|---|---|
| `main.py` | `create_app()` factory: lifespan (atomic SQLite migrations, stale CV & sync recovery, limiters, `JobManager`, `FootballSyncManager`, Intelligence/RAG services), streaming body-limit + CSRF middleware, routers |
| `desktop_runner.py` | Headless managed desktop entrypoint for Tauri: validates loopback + `allowed_hosts`, disables colors/`proxy_headers`, sets `timeout_graceful_shutdown=3.0`, and watches duplicated `stdin` fd via non-blocking Windows `PeekNamedPipe` for clean lifespan teardown |
| `config.py` | `Settings` (pydantic-settings, `FAI_` prefix, loads `backend/.env`). Validates loopback host/Ollama URLs, `num_ctx`/`num_predict`/`rag_max_evidence_tokens` budgets, bare `.pt` model, `imgsz` stride, `SecretStr` API keys |
| `logging_config.py` | Root logging setup. Chat content is never logged; `httpx`/`httpcore` silenced to `WARNING` to prevent URL/header key leaks |
| `api/health.py` | Liveness |
| `api/system.py` | Diagnostics: CPU/RAM, GPU/VRAM (NVML), Ollama version + loaded models, intelligence/RAG index + embedding status, queue states (`llm`, `gpu`, `football_sync`), package versions (torch never imported in API), plus manual CSRF-protected `POST /updates/check` |
| `api/chat.py` | Chat validation (`user`/`assistant`), context token budgeting, server system prompt, optional `grounding=true` RAG mode, shared `execute_grounded_chat`, 429/502/503 mapping |
| `api/videos.py` | Video upload, list/detail, job submission/status (`model_name`, `roi_polygon`), local `GET /models`, `GET /{video_id}/thumbnail`, paginated detections & tracks, JSON/PNG heatmaps |
| `api/live.py` | Live stream sources catalog, status, rate-limited start/stop (`model_name`, `roi_polygon`), origin-checked SSE `/events` (110s recycle + immediate shutdown), JPEG `/frame` (`CORP: same-origin`), rolling `/heatmaps/{scope}` |
| `live/models.py`, `lifecycle.py`, `ipc.py` | Immutable live configs, cooperative shutdown signal wired into `desktop_runner.py` & lifespan, and binary-framed `stdout`-isolated pipe IPC (`FL` header, bounded payload caps, full-write loop) |
| `live/sources.py` | Safe source resolution (`file_replay` demo/uploaded UUID, `webcam` 0..8, `screen` monitor/window capture, opt-in `stream_url` with DNS/IP SSRF blocklist, parser-differential guard, `#EXTM3U` HLS inspection, redirect blocking, secret redaction, 4K dim cap) |
| `live/screen_capture.py` | Deadline-paced screen/window capture: optional MIT-licensed `windows-capture` WGC backend (auto-detected) → buffer-reused `PrintWindow` → `ImageGrab` fallback |
| `live/analytics.py` | Bounded online `RollingTeamClassifier` (LRU 120 tracks, centroid-anchored CIELAB KMeans) + `RollingLiveAnalytics` (sliding window `deque`, `measured`/`estimated`/`image_normalized`, `ball_detection_ratio >= 0.15` & `>= 3` gating, quality-gated possession/passes, unavailable-metric disclosures) |
| `live/worker.py`, `manager.py` | Isolated `python -m app.live.worker` (stdin JSON config + `PeekNamedPipe` stop watch, 1-slot `LatestFrameMailbox` drop buffer, monotonic deadline pacing, ROI filtering/overlay, ball smoother, 4-class colors, annotated JPEG preview) + `LiveSessionManager` behind `gpu_limiter` (max 1 session, serialized stop, zero DB churn) |
| `services/stdio.py` | Dependency-free Win32 `PeekNamedPipe` (`WinDLL("kernel32", use_last_error=True)`) stdin reader shared by `desktop_runner.py` and `live/worker.py` |
| `api/football.py` | Sources catalog, async sync triggers & run polling, paginated leagues, standings, teams/details, players/stats, matches (strict calendar date & offset bounds), match events & team stats (`GET /matches/{id}/events`) |
| `api/intelligence.py` | Job-to-match links (`PUT/GET/DELETE`), computed standings, team analytics, H2H, player summaries, outcome probabilities (`GET /matches/{id}/probabilities`, `GET /teams/predict`), CV tactical summaries, RAG index rebuild/search, dedicated grounded `/chat`, two-layer match reports & narratives |
| `video/storage.py` | Async streaming upload, UUID4 naming, SHA-256, MP4/MOV/MKV/AVI magic-byte check, traversal guard |
| `video/probe.py` | Hardened `ffprobe` metadata extraction + container/codec/4K/120fps/duration allowlists |
| `video/sampler.py` | Sequential chunked OpenCV frame sampler (`grab()` skip + `retrieve()` sampled frames) |
| `cv/roi.py`, `models_catalog.py` | Normalized 4-corner Pitch ROI polygon filtering (point-in-polygon) + local-only `models/` catalog (bare `.pt` only, no symlinks, zero auto-download, zero `torch` in FastAPI) |
| `cv/ball_tracker.py`, `possession.py`, `officials.py` | Adaptive-conf alpha-beta ball smoother with area/aspect, head-overlap suppression, EMA box size & 2-frame jump re-acquisition + fallback COCO touchline/kit official heuristic + strictly quality-gated `estimated` possession % and passes |
| `cv/lineup_ocr.py`, `api/lineups.py`, `storage/lineup_repo.py` | Optional CPU-only `rapidocr` v3 + `onnxruntime` pre-match lineup OCR (zero `torch`/VRAM, `ocr_limiter`), deterministic parser (`estimated`), and `pre_match_lineups` persistence (`SCHEMA_VERSION=4`) |
| `cv/pipeline.py` | Lazy-loading YOLO11n or local 4-class football/futsal weights (`player`/`goalkeeper`/`referee`/`ball`) + per-class ByteTrack + ROI & ball filtering + atomic chunk persistence |
| `cv/team.py` | Upper-torso HSV grass mask + CIELAB KMeans (`k=2`) with singleton-outlier fallback (`estimated`) |
| `cv/heatmap.py` | Normalized `image_normalized` 2D density grid + atomic Unicode-safe OpenCV PNG renderer (`estimated`) |
| `cv/worker.py` | Isolated subprocess CLI entrypoint (guarantees Windows CUDA VRAM reclamation on exit) |
| `cv/jobs.py` | Async `JobManager` + `SubprocessCVRunner` behind `gpu_limiter` + `llm_limiter`-coordinated Ollama unload + post-job CV RAG refresh (outside GPU slot) |
| `football/http.py` | Hardened `FootballHttpClient` (HTTPS port-443 host allowlist, `Accept-Encoding: identity`, streaming size cap, wall-clock timeout, sliding-window rate limiter, `429`/`503` backoff, strict JSON, secret redaction) |
| `football/normalize.py` | Pure entity normalizers: Unicode diacritic folding, canonical names, strict UTC ISO-8601 kickoff conversion, bounded ints, HTTPS CDN URL sanitizer |
| `football/collectors/*` | `FootballCollector` Protocol + pluggable collectors: `openfootball`, `statsbomb` (+ `statsbomb_events.py` shots/passes/xG/possession parser with attribution), `thesportsdb`, optional `football_data_org` |
| `football/sync.py` | Async `FootballSyncManager` behind independent `football_sync` limiter, atomic sync-run + bundle completion, post-sync RAG refresh (outside sync slot), opt-in periodic refresh, clean shutdown |
| `intelligence/football_stats.py` | Pure deterministic football statistics: derived league standings (`computed`, knockout-excluded), team form/streaks/home-away/HT-FT splits, same-source H2H, scope-isolated NULL-safe player summaries |
| `intelligence/probabilities.py` | Pure-Python leakage-safe Dixon-Coles Poisson + Elo match outcome probability engine (`computed`, exact 100.0% rounding, `insufficient_data` gating) |
| `intelligence/cv_analytics.py` | Streaming honest CV spatial analytics (`measured` counts/fragmentation + `estimated` `image_normalized` team shares/centroids/separation, aspect-adjusted ball proximity & gated possession/passes when quality gates pass, explicit unavailable-metric disclosures) |
| `intelligence/embeddings.py` | CPU-only `EmbeddingProvider` Protocol: Tier 0 default pure-NumPy trigram hashing (`trigram`), `none`, and Tier 1 optional CPU ONNX (`fastembed`, zero `torch`, offline-default, thread-locked) |
| `intelligence/rag_indexer.py` | Thread-safe delta `KnowledgeIndexer` (in-memory standings, unchanged-CV skip, batched embeddings, O(1) CV & report indexing, never indexes `llm_generated` narratives) + NFKC prompt-injection sanitizer |
| `intelligence/rag.py` | Two-stage SQL-first + FTS5/Vector RRF `HybridRetriever` with calibrated similarity floors, `away_team_id` support, and compact cited `EvidenceCard`s |
| `intelligence/grounding.py` | `GroundedChatService`: conservative token budgeter, randomized `<evidence_...>` user-context isolation, NFKC pre-LLM abstention (missing evidence / forbidden CV metrics), post-LLM citation & sentence/bullet CV claim validator |
| `intelligence/reports.py` | `MatchReportService`: two-layer persisted reports (deterministic `structured_json` + SHA-256 fingerprint; opt-in low-temperature `llm_generated` narrative that never clobbers an existing ready narrative on outage) |
| `storage/db.py` | SQLite WAL bootstrap + atomic `BEGIN IMMEDIATE` `PRAGMA user_version` migrations (`SCHEMA_VERSION=3`: `match_team_stats`, `match_events`, 4-class `tracks`/`detections` CHECK rebuild), external-content FTS5 + triggers, parent-delete cleanup triggers, `CHECK`/`json_valid`/`json_type` invariants |
| `storage/repository.py` | `AnalysisRepository` Protocol + `SQLiteAnalysisRepository` |
| `storage/football_models.py`, `football_writers.py`, `football_repo.py` | `FootballDataRepository` Protocol + `SQLiteFootballDataRepository` |
| `storage/intelligence_models.py`, `intelligence_repo.py` | PG-portable `IntelligenceRepository` & `KnowledgeIndex` Protocols + SQLite WAL external-content FTS5 & two-phase float64 cosine implementations |
| `services/ollama_client.py` | `LLMClient` protocol + `OllamaClient` (`/api/chat` with validated per-call `temperature`/`num_ctx`/`num_predict`, `/api/version`, `/api/ps`, `unload`) |
| `services/limiter.py` | FIFO direct-handoff concurrency limiter with queue cap & wait timeout |
| `services/gpu_monitor.py` | Thread-locked NVML snapshot, never raises |
| `services/system_monitor.py` | psutil snapshot |
| `services/update_checker.py` | Manual opt-in GitHub Releases checker (`api.github.com`, `trust_env=False`, `follow_redirects=False`, 256 KiB cap, 30 s cooldown, strict `html_url` prefix check, zero auto-download/install) |

## Error mapping (chat)
| Condition | HTTP |
|---|---|
| Invalid input (roles, sizes, last message not from the user, non-JSON body) | 422 |
| Body > 64 KB | 413 |
| Host header not in allowlist | 400 |
| LLM queue full or wait timeout | 429 |
| Ollama returned an error (e.g. model missing) | 502 |
| Ollama unreachable / timeout | 503 |

## GPU memory policy
- Desktop apps (Windows WDDM) already use about 0.6–1.2 GB of the 6 GB.
- Qwen3 1.7B Q4 (`num_ctx=2048`) uses ~1,398 MiB model VRAM (~1.63 GB total GPU delta). YOLO11n FP16 uses `40.3–51.8 MB` in PyTorch allocations (`640–1280`) inside an isolated worker subprocess whose CUDA context is fully reclaimed by Windows on exit.
- `JobManager` acquires `gpu_limiter` (max 1 concurrent GPU job) and optionally coordinates with `llm_limiter` to unload Ollama (`keep_alive=0`) before spawning the CV worker.

## Frontend & Desktop layout (`frontend/src` & `frontend/src-tauri`)
| Module | Responsibility |
|---|---|
| `next.config.ts` & `scripts/build-desktop.mjs` | Dual-mode build: web server mode (loopback `FAI_BACKEND_ORIGIN` proxy, Host DNS-rebinding guard on rewrites & legacy redirects, 260 MB upload ceiling, 130 s timeout, CSP/CORP/COOP/XFO headers) vs. desktop static export (`FAI_TAURI_BUILD=1` → `output: "export"`, `trailingSlash: true`, strict `http://127.0.0.1:8000` validation) |
| `lib/types.ts`, `lib/api.ts`, `lib/routes.ts`, `lib/format.ts`, `lib/i18n.ts`, `lib/use-polling.ts`, `lib/runtimes-context.tsx`, `lib/use-update-check.ts` | Strict TS contracts, typed `fetch` + XHR upload client (strict loopback `NEXT_PUBLIC_API_BASE_URL` validation, strict JSON check, verified PNG/JPEG magic-byte Blob URL loader), static query-param route builders & ID validation, EN/VI/JA i18n, persistent shell-level `/runtimes` context & update-check hook |
| `components/layout/*` & `components/ui/*` | Tactical Press Room `AppShell` sidebar/drawer with clickable bottom-left `VersionUpdateCard` (`vX.Y.Z` + update popover), live `TelemetryStrip` (GPU VRAM, Ollama, RAG docs, queues), `LanguageSwitcher`, `ProvenanceBadge`, `StatusBadge`, `MetricCard`, `TeamCrest`, `FormPills`, `ProgressBar`, `PaginationControls`, `ErrorBanner`, `EmptyState` |
| `components/cv/*`, `components/videos/*` & `components/live/*` | `PitchRoiEditor` (4-corner SVG polygon), `VideoUploadDropzone`, `CreateJobModal` (model selector + ROI), `HeatmapViewer` (Blob PNG + interactive 32×18 JSON grid + leak-free cleanup), `CVTacticalPanel`, `MatchLinkPanel`; Live Studio (`LiveControlPanel`, `LivePreviewViewport` with ROI overlay, `LiveMetricsPanel` + `use-live-session.ts` SSE/polling fallback & JPEG magic-byte Blob loader) |
| `components/football/*` | `SourcesSyncPanel` (keyless & optional-key sync + RAG rebuild), `StandingsTable` (Computed vs Upstream + total/home/away), `MatchesTable`, `MatchProbabilitiesCard` (Dixon-Coles/Elo W/D/L), `MatchEventsPanel` (comparison bars, SVG 120×80 shot map, filterable timeline) |
| `components/intelligence/*` & `components/chat/*` | `ReportViewer` (Layer 1 deterministic facts/probabilities/warnings/unavailable metrics + Layer 2 opt-in Qwen3 narrative), `CitationList`, `KnowledgeSearchPanel`, `ChatStudio` / `ChatScopeSidebar` / `ChatMessageBubble` |
| `app/*` | 13 statically exportable App Router routes (`/`, `/videos`, `/videos/job?id=`, `/live`, `/football`, `/matches/detail?id=`, `/teams/detail?id=`, `/players`, `/players/detail?id=`, `/reports`, `/chat`, `/system`, `/runtimes`) plus `error.tsx` and `not-found.tsx` |
| `src-tauri/` (`lib.rs`, `backend.rs`, `security.rs`, `win_job.rs`, `tauri.conf.json`, `capabilities/default.json`) | Tauri v2 Windows desktop shell: zero-privilege capabilities (`permissions: []`, `withGlobalTauri: false`, `assetProtocol.enable: false`), CSP + security headers, `on_navigation` app-origin allowlist, rate-limited public-`https://` `on_new_window` OS browser launcher, attach-or-spawn `BackendManager` using `backend/.venv` (`-E -s`), and Win32 Job Object (`KILL_ON_JOB_CLOSE`) guaranteeing zero orphaned Python/CUDA processes |

## Release & future server profile
- `v2.5.2` complete: zero-copy Linked Local Media Library (`SCHEMA_VERSION=5`, native Win32 picker + per-launch `X-FAI-Desktop-Token`, `Missing file` / `Relink` / non-destructive `Remove`, `/live` replay picker support), optional `[ocr]` runtime entry in `/runtimes`, CPU-only scoreboard/clock OCR → Live Dixon-Coles Poisson updater, richer pre-match context (strict no-Google-scraping policy, `match_context_snapshots`), 4-point pitch homography (`pitch_meters`) + quality-gated Live xG/shots, and `scripts/eval_cv_weights.py` 4-class evaluation workflow. Optional multi-user PostgreSQL + `pgvector` server profile, auth/TLS, and nonce-CSP / Next.js 16 major upgrades remain future work outside `v2.5.2`. See ROADMAP.md and DECISIONS.md (`D-029`–`D-032`).
