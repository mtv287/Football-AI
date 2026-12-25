# FOOTBALL AI

A football (soccer) analysis platform that runs entirely on your own machine: computer vision on match video, football data, tactical intelligence, and a local AI chatbot. It uses **no paid AI APIs**. All inference runs locally on an RTX 3050 (6 GB).

> **Status:** Phase 5b Complete (Tauri v2 Desktop Shell + Liquid Glass EN/VI/JA Tactical Studio; Phase 6 Live Analysis next). See [ROADMAP.md](ROADMAP.md) and [TASKS.md](TASKS.md).

## What works today (Phases 1–5b)
- PyTorch 2.16 + CUDA 13.2 on the RTX 3050 (`scripts/verify_env.py`)
- Local LLM: Ollama + Qwen3 1.7B Q4_K_M (`scripts/bench_llm.py`)
- Computer Vision pipeline (`scripts/bench_cv_pipeline.py`):
  - Streaming video upload (magic-byte + `ffprobe` container/codec/geometry validation)
  - Chunked 2–5 FPS sampling (`cv2.VideoCapture.grab()`)
  - Ultralytics `yolo11n.pt` FP16 player & ball detection + player-only ByteTrack tracking (`lap`)
  - Jersey-color team classification (HSV pitch-green mask + CIELAB KMeans)
  - Normalized 2D density heatmaps (`all_players`, `team_0`, `team_1`, `ball`) as JSON & PNG
  - Isolated CV worker subprocess (zero `torch` in FastAPI, 100% CUDA VRAM freed on exit) + SQLite WAL persistence
- Football Data Engine (`backend/app/football/`, SQLite WAL behind `FootballDataRepository` Protocol):
  - Pluggable keyless collectors: **OpenFootball** (CC0), **StatsBomb Open Data** (with attribution + bounded lineups), **TheSportsDB Free Tier** (`key=123`)
  - Optional **football-data.org v4** collector activated by setting `FAI_FOOTBALL_DATA_API_KEY` in `backend/.env`
  - Hardened outbound HTTP (HTTPS host allowlists, `Accept-Encoding: identity`, byte cap, sliding-window rate limits, `429`/`503` backoff, secret redaction) and strict per-record provenance (`source_name`, `source_url`, `retrieved_at`)
- Football Intelligence Engine (`backend/app/intelligence/`, SQLite WAL + external-content FTS5 + local CPU vectors behind Protocols):
  - Deterministic football statistics (`computed`): derived league tables, team form/streaks/home-away/HT-FT splits, same-source H2H, scope-isolated NULL-safe player summaries
  - Honest CV tactical analytics (`measured` + `estimated` in `image_normalized` coordinates) with ball-recall quality gating (`>= 15%`), explicit unavailable-metric disclosures, and user-confirmed job-to-match linking
  - Two-tier CPU-only embeddings (Tier 0 zero-download NumPy trigram default; Tier 1 optional `[intel]` CPU ONNX via `fastembed`, zero `torch` / zero VRAM) + SQL-first hybrid FTS5/Vector RRF retrieval
  - Grounded local Qwen3 1.7B chatbot with NFKC prompt-injection sanitization, isolated `<evidence_...>` user context, deterministic pre-LLM abstention, and post-LLM citation/CV claim validation
  - Two-layer persisted match/CV reports (deterministic JSON + optional `llm_generated` tactical narrative)
- Next.js 15 Tactical Analytics Studio & Tauri v2 Desktop Shell (`frontend/`, `frontend/src-tauri/`):
  - Apple Liquid Glass pitch-emerald studio with EN/VI/JA i18n across 11 statically exportable App Router routes (Command Center, Video & CV Lab with Blob PNG + JSON grid heatmaps & job-to-match linking, Football Data Hub with upstream vs computed standings, Match Center, Team Analytics + H2H, Player Directory & NULL-safe Scoped Stats, Two-Layer Reports & Hybrid Knowledge Search, Grounded RAG Chat with inline `[E#]` citations & abstention banners, and System Telemetry)
  - Dual-mode build: web server mode (`http://127.0.0.1:3000`) with hardened loopback rewrite proxy (`next.config.ts`) and native Windows desktop shell (`football-ai-desktop.exe` via Tauri v2 + WebView2) with zero-privilege capabilities, attach-or-spawn FastAPI supervision (`Win32 Job Object` + `PeekNamedPipe` graceful shutdown), and Ollama kept external
- FastAPI backend (localhost only):
  - `GET  /health` · `GET /api/v1/system/diagnostics` · `POST /api/v1/chat` (optional `grounding=true`)
  - `POST /api/v1/videos` · `GET /api/v1/videos` · `GET /api/v1/videos/{video_id}`
  - `POST /api/v1/videos/{video_id}/jobs` · `GET /api/v1/jobs` · `GET /api/v1/jobs/{job_id}`
  - `GET  /api/v1/jobs/{job_id}/results` · `GET /api/v1/jobs/{job_id}/heatmaps/{scope}?format=json|png`
  - `GET  /api/v1/football/sources` · `POST /api/v1/football/sync` · `GET /api/v1/football/sync/runs[/{run_id}]`
  - `GET  /api/v1/football/leagues[/{league_id}/standings]` · `GET /api/v1/football/teams[/{team_id}]`
  - `GET  /api/v1/football/players[/{player_id}/stats]` · `GET /api/v1/football/matches[/{match_id}]`
  - `PUT/GET/DELETE /api/v1/intelligence/jobs/{job_id}/match-link` · `GET /api/v1/intelligence/jobs/{job_id}/tactical-summary`
  - `GET  /api/v1/intelligence/leagues/{league_id}/standings/computed` · `GET /api/v1/intelligence/teams/{team_id}/analytics`
  - `GET  /api/v1/intelligence/teams/head-to-head` · `GET /api/v1/intelligence/players/{player_id}/summary`
  - `POST /api/v1/intelligence/index/rebuild` · `GET /api/v1/intelligence/search` · `POST /api/v1/intelligence/chat`
  - `POST/GET /api/v1/intelligence/reports[/{report_id}[/narrative]]`

## Requirements
| Component | Version used | Notes |
|---|---|---|
| Windows 11 | 26200 | |
| NVIDIA driver | 621.24 (CUDA 13.5) | No CUDA Toolkit needed |
| Python | **3.13** (`py -3.13`) | The default `python` is 3.15, which has no PyTorch CUDA wheels. Always use the venv |
| Ollama | 0.40.25 | Models stored in `F:\AI\ollama-models` |
| Git | MinGit 2.56.1 | Per-user install |
| Node.js | **22.24.0 LTS** (`npm 10.9.9`) | Per-user portable install in `%LOCALAPPDATA%\Programs\nodejs` |
| Rust / Tauri v2 | **Rust 1.100.0** · `@tauri-apps/cli 2.13.1` | MSVC Build Tools 2026 + Windows WebView2 Runtime (`159.x`) |
| FFmpeg | 9.1 | Video probing & later live phases |

## Setup (fresh machine)
```powershell
cd F:\FootballAI
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install --upgrade pip
# 1) PyTorch with CUDA. MUST use the CUDA index, otherwise you get a CPU-only build
backend\.venv\Scripts\python.exe -m pip install torch==2.16.0 torchvision --index-url https://download.pytorch.org/whl/cu132
# 2) Backend + CV + dev tools
cd backend; .\.venv\Scripts\python.exe -m pip install -e ".[cv,dev]"; cd ..
# 3) Disable Ultralytics analytics (privacy)
backend\.venv\Scripts\yolo.exe settings sync=False
# 4) Ollama (user env vars, then install, then pull the model)
[Environment]::SetEnvironmentVariable('OLLAMA_MODELS','F:\AI\ollama-models','User')
[Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS','1','User')
[Environment]::SetEnvironmentVariable('OLLAMA_NUM_PARALLEL','1','User')
winget install --id Ollama.Ollama -e
ollama pull qwen3:1.7b
```

## Run
### Desktop App (Tauri v2 — Recommended)
```powershell
# 1) Optional: start Ollama externally if you want Qwen3 chat/narratives
ollama serve

# 2) Launch the desktop app (dev mode or release binary)
# Auto-starts backend/.venv FastAPI on 127.0.0.1:8000 (or attaches if already running)
cd F:\FootballAI\frontend
npm run tauri:dev                        # hot-reload desktop dev
# Or build & launch release binary:
npx tauri build --no-bundle
.\src-tauri\target\release\football-ai-desktop.exe
```

### Web Studio (Browser Dev / Server Mode)
```powershell
# 1) Start Ollama (Start menu "Ollama", or in a terminal: ollama serve)
# 2) Start FastAPI backend on 127.0.0.1:8000
cd F:\FootballAI\backend
copy ..\.env.example .env      # optional; defaults are safe
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000

# 3) Start Next.js Tactical Studio on 127.0.0.1:3000 (in a second terminal)
cd F:\FootballAI\frontend
npm install                    # first time only
npm run dev                    # or: npm run build; npm run start
```
Open **http://127.0.0.1:3000** in your browser. Interactive FastAPI docs: http://127.0.0.1:8000/docs
Then:
```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/system/diagnostics | ConvertTo-Json -Depth 5
$body = @{ messages = @(@{ role = 'user'; content = 'What is a false nine?' }) } | ConvertTo-Json -Depth 3
Invoke-RestMethod http://127.0.0.1:8000/api/v1/chat -Method Post -ContentType 'application/json' -Body $body
# Sync keyless OpenFootball Premier League 2025-26 data and list matches
$sync = @{ source = 'openfootball'; params = @{ league_code = 'en.1'; season = '2025-26' } } | ConvertTo-Json -Depth 3
Invoke-RestMethod http://127.0.0.1:8000/api/v1/football/sync -Method Post -ContentType 'application/json' -Body $sync
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/football/matches?source=openfootball&limit=5'
```
Interactive API docs: http://127.0.0.1:8000/docs

## Verify / test
```powershell
cd F:\FootballAI
backend\.venv\Scripts\python.exe scripts\verify_env.py      # CUDA / GPU check
backend\.venv\Scripts\python.exe scripts\bench_yolo.py      # YOLO image/video benchmark
backend\.venv\Scripts\python.exe scripts\bench_cv_pipeline.py --video data\football1.mp4  # Full Phase 2 CV benchmark
backend\.venv\Scripts\python.exe scripts\bench_llm.py       # Qwen benchmark (Ollama running)
cd backend
.\.venv\Scripts\python.exe -m pytest --cov=app              # backend unit tests
$env:FAI_RUN_INTEGRATION="1"; .\.venv\Scripts\python.exe -m pytest -m integration   # live GPU + Ollama tests
cd ..\frontend
npm run test:coverage                                       # frontend Vitest + RTL suite
npm run typecheck; npm run lint; npm run build; npm run build:desktop
cd src-tauri
cargo fmt --check; cargo test --lib; cargo clippy --all-targets -- -D warnings
```
More detail: [TESTING.md](TESTING.md).

## Troubleshooting
| Symptom | Fix |
|---|---|
| `torch.cuda.is_available()` is False | A CPU wheel was installed. Reinstall with `--index-url .../cu132` |
| `/api/v1/chat` returns 503 | Ollama is not running: start the Ollama app or run `ollama serve` |
| `/api/v1/chat` returns 502 "model not found" | Run `ollama pull qwen3:1.7b` |
| `/api/v1/chat` returns 429 | The LLM is busy (1 request at a time + small queue). Retry |
| 400 "Invalid host header" | Use `127.0.0.1`/`localhost`, or add the host to `FAI_ALLOWED_HOSTS` |
| Ollama tray app logs "Unable to init instance" | Run `ollama serve` in a terminal instead (seen in the agent session) |
| CUDA out of memory | Close GPU-heavy apps. Unload Qwen: `ollama stop qwen3:1.7b` |

## Documentation
[ARCHITECTURE.md](ARCHITECTURE.md) · [ROADMAP.md](ROADMAP.md) · [TASKS.md](TASKS.md) · [CHANGELOG.md](CHANGELOG.md) · [TESTING.md](TESTING.md) · [HARDWARE_PROFILE.md](HARDWARE_PROFILE.md) · [DECISIONS.md](DECISIONS.md)

## Licenses of key components
Ultralytics YOLO: **AGPL-3.0** (see DECISIONS.md D-003) · `lap`: BSD-2-Clause · `python-multipart`: Apache-2.0 · Qwen3: Apache-2.0 · Ollama: MIT · PyTorch: BSD-3 · FastAPI: MIT · OpenCV: Apache-2.0 · Tauri v2: Apache-2.0 / MIT
