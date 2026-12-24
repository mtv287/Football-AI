# Testing

## Layers
| Layer | Location | Needs | Command (from `backend/`) |
|---|---|---|---|
| Unit | `tests/unit` | nothing (Ollama mocked with `httpx.MockTransport` / a fake client, NVML faked) | `.\.venv\Scripts\python.exe -m pytest` |
| Integration (live) | `tests/integration` | Ollama running with `qwen3:1.7b`, GPU | `$env:FAI_RUN_INTEGRATION="1"; .\.venv\Scripts\python.exe -m pytest -m integration` |
| Environment | `scripts/verify_env.py` | GPU | `..\backend\.venv\Scripts\python.exe ..\scripts\verify_env.py` |
| Benchmarks | `scripts/bench_yolo.py`, `scripts/bench_llm.py` | GPU, Ollama | see README |
| Lint | ruff (`pyproject.toml`) | n/a | `.\.venv\Scripts\ruff.exe check app tests ..\scripts` |
| Frontend Unit & UI | `frontend/src/**/__tests__` | Node 22 LTS (jsdom, mocked API) | `cd frontend; npm run test:coverage` |
| Frontend Type/Lint/Build | `frontend/` | Node 22 LTS | `cd frontend; npm run typecheck; npm run lint; npm run build` |
| Live Proxy & Browser UI | `127.0.0.1:3000` → `:8000` | FastAPI + Next.js + GPU | Live 10-step proxy/upload/CV/sync script + browser inspection across 5 routes |

## Coverage
Target ≥ 80 %. Run: `.\.venv\Scripts\python.exe -m pytest --cov=app --cov-report=term-missing`.

## What the unit tests cover
- **Config:** safe defaults, env overrides, rejection of non-positive / unbounded / inf limits, malformed or non-loopback Ollama URLs (without opt-in), wildcard CORS, unknown log levels.
- **OllamaClient:** payload shape (`stream=false`, `think=false`, `num_ctx`, `num_predict`, `keep_alive`), parsing, connect / timeout / protocol errors → `OllamaUnavailableError`, HTTP errors / malformed JSON / non-list payloads → `OllamaResponseError`, sanitized error text, non-numeric timing fields, proxy env ignored.
- **Limiter:** active/waiting accounting, FIFO order, no barging, cancellation before and after hand-off, queue-full rejection, wait timeout.
- **Monitors:** psutil values plausible; NVML stats mapping; NVML unavailable path.
- **API:** health, diagnostics (Ollama up/down), chat success, server-side system prompt, 422/413/400/403/429/502/503 mapping, security headers, docs toggle, CORS allowlist, lifespan closes clients, video upload (magic bytes, oversize 413, bad ext 415, corrupt 422, cross-site POST CSRF 403), job submission/results/pagination, inverted range 422, JSON & PNG heatmaps.
- **Storage (`test_storage.py`):** SQLite WAL + foreign keys, video/job CRUD, stale job recovery, terminal state guard (`finish_job`), composite FK (`tracks` → `detections`), chunk pagination, heatmap scopes.
- **Video (`test_video.py`):** streaming upload + SHA-256 + magic-byte check + traversal guard, `ffprobe` parsing + decode-bomb/codec rejection + timeout, `grab()` chunked sampler on synthetic MP4.
- **CV (`test_cv_team.py`, `test_cv_heatmap.py`, `test_cv_pipeline.py`, `test_cv_jobs.py`):** HSV grass masking, Lab red/blue & white/black & singleton referee outlier KMeans, density grids + PNG rendering, stubbed chunked pipeline, worker CLI validation, `JobManager` single-GPU serialization, Ollama unload, failure handling.
- **Live CV Integration (`test_cv_live.py`):** full upload → `ffprobe` → isolated GPU worker (`yolo11n.pt` + ByteTrack) → team split → SQLite → heatmaps JSON & PNG on `data/football1.mp4`, asserting `torch` is never imported in FastAPI.
- **Football Storage (`test_football_storage.py`):** SQLite WAL football tables, FKs/CHECKs/`json_valid`, idempotent upserts, atomic rollback & `complete_sync_run_with_bundle` CAS, LIKE wildcard escaping, Unicode folded search, `NULLS LAST` match ordering, `PRAGMA query_only=ON` read snapshots, `EXPLAIN QUERY PLAN` index verification, stale sync-run recovery.
- **Football HTTP & Normalizers (`test_football_http.py`):** HTTPS port-443 host allowlist, `Accept-Encoding: identity`, streaming size cap, sliding-window rate limiter, `429` `Retry-After` backoff, secret redaction, strict JSON (`NaN`/`RecursionError`), UTC ISO-8601 kickoff offset conversion, HTTPS CDN `badge_url` sanitizer, coaching-role filter.
- **Football Collectors & Sync (`test_football_collectors.py`, `test_football_sync.py`):** `httpx.MockTransport` fixtures for OpenFootball, StatsBomb Open Data (matches + lineups + player stats), TheSportsDB (key `123` + custom-key URL redaction + coach filtering), and `football-data.org` v4 (configured/unconfigured, 403 scorers fallback, malformed payloads); `FootballSyncManager` queue cap, serialization, cancellation, auto-sync & graceful shutdown.
- **Football API (`test_football_api.py`):** `/api/v1/football/*` endpoints, 202 async sync, 404/422/429/503 mapping, impossible calendar date & huge-offset 422 guards, cross-site POST CSRF 403, `httpx`/`httpcore` logger silencing, secret non-leakage in sources & diagnostics.
- **Live Football Integration (`test_football_live.py`):** live sync + SQLite WAL persistence + REST queries against OpenFootball (`2024-25/en.1.json`, 380 matches), StatsBomb Open Data (1. Bundesliga + lineups), and TheSportsDB free tier (`key=123` teams + standings).
- **Intelligence Storage (`test_intelligence_storage.py`):** atomic `PRAGMA user_version` migrations (including legacy v0→v2 upgrade), `video_match_links` & `match_reports` CHECK invariants + `allow_nan=False`, external-content trigger-maintained FTS5 `integrity-check`, `away_team_id` scoping, similarity-floor vector search, and parent-delete orphan cleanup triggers.
- **Intelligence Analytics (`test_intelligence_analytics.py`):** knockout-excluded computed standings (`total`/`home`), team form/streaks/home-away/HT-FT splits, same-source H2H guard, scope-isolated NULL-safe player summaries with paired per-90 rates, and honest CV tactical summaries (`image_normalized` coords, ball-recall gating, confirmed match link mapping, unavailable-metric disclosures).
- **RAG, Grounding, Reports & API (`test_intelligence_rag.py`, `test_intelligence_chat_and_reports.py`, `test_intelligence_api.py`):** deterministic trigram embeddings, optional `onnx_cpu` provider factory, NFKC sanitizer, incremental delta indexing, context token budgeting, isolated `<evidence_...>` user-context prompts, two-layer reports (preserving ready narratives on transient LLM outage), `/api/v1/intelligence/*` & `/api/v1/chat` (`grounding=true`), `Transfer-Encoding: chunked` 413 guard, diagnostics, and `"torch" not in sys.modules`.
- **Golden Grounding Eval Suite (`test_intelligence_eval.py`):** 33 parametrized cases verifying pre-LLM abstention on 10 forbidden CV metric requests + NFKC fullwidth bypass, 6 missing-scope + unscoped out-of-domain trigram abstention cases, 6 grounded SQL/hybrid queries with prompt-injection neutralization, and 9 post-LLM citation/bullet-list CV claim validation checks.
- **Live Intelligence Integration (`test_intelligence_live.py`):** live OpenFootball 2024-25 sync (380 matches) + computed standings + RTX 3050 GPU CV job (`football1.mp4`) + job-to-match link + CV tactical summary + RAG index rebuild + deterministic abstention + live Qwen3 1.7B grounded chat + combined two-layer match report narrative (zero `torch` in FastAPI).
- **Frontend Unit & Component Suite (`frontend/src/**/__tests__`):** 33 tests across 11 Vitest + React Testing Library suites covering API client serialization & error sanitization, strict `image/png` + PNG magic-byte Blob URL validation (rejecting `image/svg+xml` and invalid signatures), Blob URL revocation on partial failure/unmount, allowlisted HTTPS badge/external URL guards, safe route param decoding, citation tokenization (`[E#]` vs `[F#]`), `AppShell`/`TelemetryStrip`, `HeatmapViewer` PNG/JSON grid & keyboard tab navigation, `CVTacticalPanel` honest disclosures, `MatchLinkPanel` side-conflict validation, `StandingsTable` computed/upstream & home/away switching, `SourcesSyncPanel` & `MatchesTable`, `ReportViewer` two-layer narrative + unavailable metrics, `KnowledgeSearchPanel`, and `ChatStudio` grounded citations, deterministic abstention, draft restoration, and general Qwen3 mode.
- **Phase 5a Live Proxy & Browser Verification:** Verified against live FastAPI (`127.0.0.1:8000`) + production Next.js (`127.0.0.1:3000`): security headers, DNS-rebinding `Host` guard (`404`), 23.8 MB `football1.mp4` upload (`0.53s`), RTX 3050 YOLO11n CV job (`151` frames), PNG heatmap (`70,219` bytes, `CORP=same-origin`), keyless OpenFootball 2024-25 sync (`401` records), job-to-match link, combined report, deterministic abstention, and browser UI inspection across `/`, `/videos/jobs/<id>`, `/football`, `/reports`, and `/chat` with 0 console errors.

## Results log
| Date | Suite | Result |
|---|---|---|
| 2026-12-22 | unit (Phase 1 first GREEN) | 46 passed, 2 skipped, coverage 96 % |
| 2026-12-23 | unit + live integration (`FAI_RUN_INTEGRATION=1`) | 74 passed, 0 warnings, coverage 97 %, `ruff` clean |
| 2026-12-24 | Phase 2 unit + live GPU CV (`tests/unit` + `test_cv_live.py`) | **119 passed, 0 warnings, coverage 87 %**, `ruff` clean (13.49 s) |
| 2026-12-24 | `scripts/bench_cv_pipeline.py` on `data/football1.mp4` | 640 / 960 / 1280 verified (18.3–31.2 sampled fps, 40.3–51.8 MB peak Torch VRAM) |
| 2026-12-24 | Phase 3 unit + live keyless football (`tests/unit` + `test_football_live.py`) | **151 passed (148 unit + 3 live), 0 warnings, coverage 86 %**, `ruff` clean |
| 2026-12-24 | Phase 4 unit + golden eval + live Intelligence (`tests/unit` + `test_intelligence_live.py`) | **211 passed (210 unit + 1 live E2E), 0 warnings, coverage 86 %**, `ruff` clean |
| 2026-12-24 | Phase 5a frontend Vitest + typecheck + lint + build + live proxy/browser E2E | **33 passed (11 suites), 91.9% lines / 82.9% funcs**, `tsc` & `eslint` 0 errors/0 warnings, `next build` clean, 10/10 live proxy checks + 5-route browser audit (0 console errors), `backend/` untouched |
