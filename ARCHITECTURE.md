# Architecture

## Principles
- **Local-first:** every inference runs on the local GPU/CPU. The Internet is used only for football data (Phase 3+).
- **Single-GPU discipline:** at most one heavy GPU job at a time, enforced in code (limiters) and in Ollama (`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`).
- **The LLM interprets, CV measures:** a text-only LLM never "watches" video. The CV pipeline produces structured data, which is passed to the LLM. Outputs are tagged as `measured`, `estimated` or `llm_generated`.
- **Independent modules with clear interfaces.** The API layer depends on protocols (e.g. `LLMClient`), not concrete classes.
- **Bound to 127.0.0.1.** Nothing is exposed publicly.

## Phase 1–3 component view
```mermaid
flowchart LR
    subgraph Client
        U["curl / browser / future Next.js + Tauri"]
    end
    subgraph Backend["FastAPI (127.0.0.1:8000, zero torch)"]
        MW["Middleware: TrustedHost, CORS, cross-site CSRF, body limits, headers"]
        H["/health"]
        D["/api/v1/system/diagnostics"]
        C["/api/v1/chat"]
        V["/api/v1/videos & /api/v1/jobs"]
        F["/api/v1/football/*"]
        L["ConcurrencyLimiters: llm (1+4), gpu (1+8), football_sync (1+4)"]
        JM["JobManager + SubprocessCVRunner"]
        FS["FootballSyncManager + 4 Pluggable Collectors"]
        OC["OllamaClient (httpx, trust_env=False)"]
        REPO["SQLiteAnalysisRepository + SQLiteFootballDataRepository (WAL)"]
        SM["system_monitor (psutil)"]
        GM["gpu_monitor (NVML)"]
    end
    subgraph Workers["Isolated GPU Processes"]
        O["Ollama 127.0.0.1:11434 / qwen3:1.7b"]
        W["python -m app.cv.worker (YOLO11n + ByteTrack + Teams + Heatmaps)"]
        G["RTX 3050 6 GB"]
    end
    subgraph Upstream["Permitted Free Football Sources (HTTPS allowlisted)"]
        OF["OpenFootball (CC0) / StatsBomb Open Data / TheSportsDB (key 123)"]
        FD["football-data.org v4 (optional FAI_FOOTBALL_DATA_API_KEY)"]
    end
    U --> MW --> H
    MW --> D --> SM
    D --> GM --> G
    D --> OC
    MW --> C --> L --> OC --> O --> G
    MW --> V --> REPO
    V --> JM --> L
    JM --> OC
    JM --> W --> G
    W --> REPO
    MW --> F --> REPO
    F --> FS --> L
    FS --> REPO
    FS --> OF
    FS --> FD
```

## Backend layout (`backend/app`)
| Module | Responsibility |
|---|---|
| `main.py` | `create_app()` factory: lifespan (SQLite init, stale CV & sync recovery, limiters, `JobManager`, `FootballSyncManager`), middleware, routers |
| `config.py` | `Settings` (pydantic-settings, `FAI_` prefix, loads `backend/.env`). Validates limits, loopback Ollama URL, bare `.pt` model, `imgsz` stride, `SecretStr` API keys |
| `logging_config.py` | Root logging setup. Chat content is never logged; `httpx`/`httpcore` silenced to `WARNING` to prevent URL/header key leaks |
| `api/health.py` | Liveness |
| `api/system.py` | Diagnostics: CPU/RAM, GPU/VRAM (NVML), Ollama version + loaded models, queue states (`llm`, `gpu`, `football_sync`), package versions (torch never imported in API) |
| `api/chat.py` | Chat validation (`user`/`assistant`), server system prompt, limiter, 429/502/503 mapping |
| `api/videos.py` | Video upload, list/detail, job submission/status, paginated detections & tracks, JSON/PNG heatmaps |
| `api/football.py` | Sources catalog, async sync triggers & run polling, paginated leagues, standings, teams/details, players/stats, matches (strict calendar date & offset bounds) |
| `video/storage.py` | Async streaming upload, UUID4 naming, SHA-256, MP4/MOV/MKV/AVI magic-byte check, traversal guard |
| `video/probe.py` | Hardened `ffprobe` metadata extraction + container/codec/4K/120fps/duration allowlists |
| `video/sampler.py` | Sequential chunked OpenCV frame sampler (`grab()` skip + `retrieve()` sampled frames) |
| `cv/pipeline.py` | Lazy-loading YOLO11n + player-only ByteTrack + raw ball preservation, atomic chunk persistence |
| `cv/team.py` | Upper-torso HSV grass mask + CIELAB KMeans (`k=2`) with singleton-outlier fallback (`estimated`) |
| `cv/heatmap.py` | Normalized `image_normalized` 2D density grid + atomic Unicode-safe OpenCV PNG renderer (`estimated`) |
| `cv/worker.py` | Isolated subprocess CLI entrypoint (guarantees Windows CUDA VRAM reclamation on exit) |
| `cv/jobs.py` | Async `JobManager` + `SubprocessCVRunner` behind `gpu_limiter` + `llm_limiter`-coordinated Ollama unload |
| `football/http.py` | Hardened `FootballHttpClient` (HTTPS port-443 host allowlist, `Accept-Encoding: identity`, streaming size cap, wall-clock timeout, sliding-window rate limiter, `429`/`503` backoff, strict JSON, secret redaction) |
| `football/normalize.py` | Pure entity normalizers: Unicode diacritic folding, canonical names, strict UTC ISO-8601 kickoff conversion, bounded ints, HTTPS CDN URL sanitizer |
| `football/collectors/*` | `FootballCollector` Protocol + pluggable collectors: `openfootball`, `statsbomb`, `thesportsdb`, optional `football_data_org` |
| `football/sync.py` | Async `FootballSyncManager` behind independent `football_sync` limiter, atomic sync-run + bundle completion, opt-in periodic refresh, clean shutdown |
| `storage/db.py` | SQLite WAL bootstrap (`busy_timeout=15000`, `PRAGMA query_only=ON` read snapshots, `BEGIN IMMEDIATE` writes, FKs, CHECKs, `json_valid`, composite indexes) |
| `storage/repository.py` | `AnalysisRepository` Protocol + `SQLiteAnalysisRepository` (Phase 4 PostgreSQL-ready) |
| `storage/football_models.py`, `football_writers.py`, `football_repo.py` | `FootballDataRepository` Protocol + `SQLiteFootballDataRepository` (pre-deduplicated atomic bundle upserts, index-aligned static SQL, single-snapshot pagination, Phase 4 PG-ready) |
| `services/ollama_client.py` | `LLMClient` protocol + `OllamaClient` (`/api/chat`, `/api/version`, `/api/ps`, `unload`) |
| `services/limiter.py` | FIFO direct-handoff concurrency limiter with queue cap & wait timeout |
| `services/gpu_monitor.py` | Thread-locked NVML snapshot, never raises |
| `services/system_monitor.py` | psutil snapshot |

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

## Planned modules (later phases)
PostgreSQL + `pgvector` backend swap (behind `AnalysisRepository` & `FootballDataRepository`) + Intelligence Engine & RAG (Phase 4), Next.js frontend & Tauri desktop app (Phase 5), Live stream ingestion (Phase 6), Optimization & Release (Phase 7). See ROADMAP.md.
