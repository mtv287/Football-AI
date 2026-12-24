# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Environment & foundation: CUDA, YOLO, Ollama/Qwen, FastAPI, health, diagnostics, chat, tests | **Completed (2026-12-23)** |
| 2 | Computer vision: detection pipeline, players/ball, ByteTrack, team classification, video upload, results storage, heatmaps | **Completed (2026-12-24)** |
| 3 | Football data: SQLite WAL behind `FootballDataRepository` Protocol, pluggable keyless collectors (OpenFootball, StatsBomb Open Data, TheSportsDB free tier) + optional `football-data.org` v4, normalizers with provenance, async sync manager, REST APIs | **Completed (2026-12-24)** |
| 4 | Football intelligence: PostgreSQL + pgvector migration (behind Protocols), statistics engine, CV integration, tactical/player/team analysis, RAG, chatbot grounding, match reports | Not started |
| 5 | Web & desktop: Next.js dashboard, upload, match/player pages, chat UI, Tauri app | Not started |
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

## Phase 4 entry notes
- Swap `SQLiteAnalysisRepository` and `SQLiteFootballDataRepository` with PostgreSQL + `pgvector` behind their existing Protocols (see `DECISIONS.md` D-012 & D-014 for type/index migration notes: `TEXT` deterministic entity IDs stay `TEXT`, `data_sync_runs.id` → `UUID`, `*_json` → `JSONB`, timestamps → `TIMESTAMPTZ`, `pg_trgm` GIN indexes for name search, `pgvector` embeddings for RAG).
- Ground local Qwen3 chat in structured football DB + CV stats via RAG, tagging derived metrics `estimated` / `computed` and LLM prose `llm_generated`.
