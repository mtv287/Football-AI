# FOOTBALL AI

A local-first football (soccer) analysis platform: computer vision on match video and live streams, football data ingestion, tactical intelligence, and a grounded local AI chatbot. It uses **no paid AI APIs** — all inference runs on your own machine.

> **Status:** **`v2.1.0`** — Stable portable `FootballAI-win64x.zip`, in-app pure-Rust staged self-updater (**Update & Restart**), tightened ball smoother + COCO referee/linesman heuristic + explicit local 4-class model import (`models/README.md`), optional CPU-only pre-match lineup OCR (`[ocr]` extra, `SCHEMA_VERSION=4`), StatsBomb Open Data events & Dixon-Coles Poisson/Elo probabilities, Pitch ROI, optional WGC capture, and EN/VI/JA Tactical Press Room UI. See [ROADMAP.md](ROADMAP.md), [TASKS.md](TASKS.md), and [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

## What works today (Phases 1–6)
- **Local GPU & LLM Runtime:** PyTorch + CUDA (`scripts/verify_env.py`) and local Ollama + `qwen3:1.7b` (`scripts/bench_llm.py`)
- **Computer Vision Pipeline (`backend/app/cv/`, `scripts/bench_cv_pipeline.py`):**
  - Streaming video upload (magic-byte + `ffprobe` container/codec/geometry validation)
  - Chunked 2–5 FPS sampling (`cv2.VideoCapture.grab()`)
  - Ultralytics `yolo11n.pt` (plus optional local-only football/futsal 4-class `.pt` weights: `player` / `goalkeeper` / `referee` / `ball`, never auto-downloaded) FP16 detection + per-class ByteTrack tracking (`lap`)
  - 4-corner **Pitch ROI polygon** filtering (exclude spectators/coaches outside the pitch) and timestamp-based **ball temporal smoother / outlier jump filter**
  - Jersey-color team classification (HSV pitch-green mask + CIELAB KMeans; excludes GK/referee when labeled)
  - Normalized 2D density heatmaps (`all_players`, `team_0`, `team_1`, `ball`) as JSON & PNG plus quality-gated `estimated` possession % and pass counts (otherwise `insufficient_data`)
  - Isolated CV worker subprocess (zero `torch` in FastAPI, CUDA VRAM freed on exit) + SQLite WAL persistence
- **Live Stream & Screen Capture Studio (`backend/app/live/`, `/live`):**
  - Real-time sampled YOLO11n (or local 4-class `.pt`) + ByteTrack + Pitch ROI + ball smoother + rolling team clustering & 32×18 spatial heatmaps (1–30 FPS, 4 hardware presets)
  - Safe sources: local `file_replay` (demo clip or uploaded video), local **Webcam**, deadline-paced **Windows Screen / Window Capture** (optional MIT-licensed `windows-capture` WGC backend with automatic fallback to buffer-reused `PrintWindow` and `ImageGrab`), and opt-in SSRF-hardened `rtsp`/`rtsps`/`http`/`https` streams (`FAI_LIVE_ALLOW_STREAM_URL=true`)
  - 1-slot latest-frame mailbox (flat RAM), SSE telemetry with automatic polling fallback, and JPEG Blob preview
- **Football Data Engine (`backend/app/football/`, SQLite WAL behind `FootballDataRepository` Protocol):**
  - Keyless collectors: **OpenFootball** (CC0), **StatsBomb Open Data** (with attribution + bounded lineups + match events: shots, passes, xG, possession), **TheSportsDB Free Tier** (`key=123`)
  - Optional **football-data.org v4** collector activated via `FAI_FOOTBALL_DATA_API_KEY` in `backend/.env`
  - Hardened outbound HTTP (HTTPS host allowlists, byte caps, sliding-window rate limits, `429`/`503` backoff, secret redaction) and per-record provenance (`source_name`, `source_url`, `retrieved_at`)
- **Football Intelligence Engine (`backend/app/intelligence/`, SQLite WAL + FTS5 + local CPU vectors):**
  - Deterministic stats (`computed`): derived league tables, team form/streaks/home-away/HT-FT splits, same-source H2H, scope-isolated NULL-safe player summaries, and **Dixon-Coles Poisson + Elo** Win/Draw/Loss (%) outcome probabilities (`computed`)
  - Honest CV tactical analytics (`measured` + `estimated` in `image_normalized` coordinates) with ball-recall quality gating (`>= 15%`), explicit unavailable-metric disclosures, and user-confirmed job-to-match linking
  - Two-tier CPU-only embeddings (Tier 0 zero-download NumPy trigram default; Tier 1 optional `[intel]` CPU ONNX via `fastembed`) + SQL-first hybrid FTS5/Vector RRF retrieval
  - Grounded local Qwen3 chatbot with prompt-injection sanitization, isolated `<evidence_...>` context, deterministic pre-LLM abstention (reads pre-computed StatsBomb/probability tables and quality-gated CV estimates; never fabricates metrics), and post-LLM citation/CV claim validation
  - Two-layer persisted match/CV reports (deterministic JSON + outcome probability strip + optional `llm_generated` narrative)
- **Next.js 15 Studio & Tauri v2 Desktop Shell (`frontend/`, `frontend/src-tauri/`):**
  - Matte **Tactical Press Room** UI with **EN / VI / JA** i18n across 13 statically exportable App Router routes (Command Center, Video & CV Lab, Live Studio, Football Data Hub, Match Center with events/shot map/probabilities, Team Analytics + H2H, Players, Reports & Search, Grounded AI Chat, System Telemetry, Persistent Runtimes Manager) plus clickable bottom-left **`v2.0.0`** update popover
  - Dual-mode build: web mode (`http://127.0.0.1:3000`) with hardened loopback rewrite proxy and native Windows desktop shell (`football-ai-desktop.exe` via Tauri v2 + WebView2) with Win32 Job Object + `PeekNamedPipe` graceful backend cleanup
- **FastAPI backend (localhost only):**
  - `GET  /health` · `GET /api/v1/system/diagnostics` · `POST /api/v1/system/updates/check` (manual opt-in) · `POST /api/v1/chat` (optional `grounding=true`)
  - `POST/GET /api/v1/videos[/{video_id}[/jobs|/thumbnail]]` · `GET /api/v1/videos/models` · `POST /api/v1/models/import` · `GET /api/v1/jobs[/{job_id}[/results|/heatmaps/{scope}]]`
  - `GET /api/v1/lineups/status` · `POST /api/v1/lineups/extract` (optional CPU `[ocr]`) · `GET/POST/DELETE /api/v1/lineups[/{lineup_id}]`
  - `GET  /api/v1/live/sources` · `GET /api/v1/live/status` · `POST /api/v1/live/start` · `POST /api/v1/live/stop` · `GET /api/v1/live/events` · `GET /api/v1/live/frame` · `GET /api/v1/live/heatmaps/{scope}`
  - `GET  /api/v1/football/sources` · `POST /api/v1/football/sync` · `GET /api/v1/football/sync/runs[/{run_id}]` · `leagues` · `teams` · `players` · `matches[/{match_id}/events]`
  - `PUT/GET/DELETE /api/v1/intelligence/jobs/{job_id}/match-link` · `tactical-summary` · `standings/computed` · `analytics` · `head-to-head` · `summary` · `matches/{match_id}/probabilities` · `teams/predict` · `index/rebuild` · `search` · `chat` · `reports[/{report_id}[/narrative]]`

## Requirements
| Component | Requirement | Notes |
|---|---|---|
| OS | **Windows 10/11** (64-bit) | Desktop shell & `PrintWindow` screen capture target Windows |
| GPU | NVIDIA GPU recommended (6 GB+ VRAM) | Reference machine uses RTX 3050 6 GB; CPU-only also works at lower FPS |
| Python | **3.12 or 3.13** | Always install into `backend\.venv` (avoid Python versions without PyTorch CUDA wheels) |
| Git | Any recent version | e.g., `winget install Git.Git` |
| Node.js | **22 LTS** (or 18+) | Bundles `npm` for `frontend/` |
| Ollama | Latest (`ollama.com`) | Required only for local LLM chat & AI report narratives |
| FFmpeg | Optional (`ffprobe` recommended) | Used for video probing & metadata extraction |
| Rust / Tauri v2 | Optional (for desktop build only) | Stable Rust (`msvc`) + Visual Studio C++ Build Tools + WebView2 Runtime |

### Recommended Live Studio Presets
| Preset | Suggested Hardware | Settings |
|---|---|---|
| **Low PC** | CPU / iGPU · 8 GB RAM | `2 FPS · 480px · 30s` |
| **Balanced** | GTX 1650 / RTX 3050 · 16 GB RAM | `5 FPS · 640px · 60s` |
| **High** | RTX 3050 / 3060 / 4060 | `15 FPS · 640px · 60s` |
| **Ultra** | RTX 4070+ · 24 GB+ RAM | `30 FPS · 960px · 60s` |

## Setup (fresh machine — Windows PowerShell)
```powershell
git clone https://github.com/mtv287/Football-AI.git
cd Football-AI

# 1) Create Python virtual environment
py -3.13 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install --upgrade pip

# 2) Install PyTorch
#    With NVIDIA GPU (adjust cu124/cu132 to match your driver):
backend\.venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
#    Without NVIDIA GPU (CPU-only fallback):
#    backend\.venv\Scripts\python.exe -m pip install torch torchvision

# 3) Install backend + CV + dev dependencies
cd backend
.\.venv\Scripts\python.exe -m pip install -e ".[cv,dev]"
cd ..

# 4) Optional: disable Ultralytics telemetry
backend\.venv\Scripts\yolo.exe settings sync=False

# 5) Optional: install Ollama for local Qwen3 chat & report narratives
[Environment]::SetEnvironmentVariable('OLLAMA_MAX_LOADED_MODELS','1','User')
[Environment]::SetEnvironmentVariable('OLLAMA_NUM_PARALLEL','1','User')
# Optional: store Ollama models on a custom drive/folder:
# [Environment]::SetEnvironmentVariable('OLLAMA_MODELS','D:\ollama-models','User')
winget install --id Ollama.Ollama -e
ollama pull qwen3:1.7b

# 6) Install frontend dependencies
cd frontend
npm install
cd ..
```

> **Sample clip:** Place any short legal football `.mp4` clip at `data\football1.mp4` for the built-in Live Demo Replay option and CV benchmarks (`data/` and `*.mp4` are git-ignored).

## Run
### Option A — Portable ZIP Desktop App (v2.1.0, Recommended)
Download **`FootballAI-win64x.zip`** from Releases (or build locally with `scripts\build_release.ps1`), extract it to a writable folder, and run **`FOOTBALL AI.exe`**.

- On first run, if Python 3.13, `backend\.venv`, PyTorch, or `models\yolo11n.pt` are missing, FOOTBALL AI opens cleanly into the built-in **Runtimes** screen.
- Click **Setup Missing** to install required components in order with live streamed logs; once verified, the app auto-starts the local backend and resumes into the Command Center without restarting.
- Optional tools (**Ollama**, **`qwen3:1.7b`**, **`ffprobe`**) and local 4-class YOLO models (`models/README.md`) can be managed from **Runtimes**.
- Optional CPU-only lineup OCR (`zero torch`, `zero VRAM`): `backend\.venv\Scripts\python.exe -m pip install -e "backend[ocr]"` (`rapidocr>=3.0,<4` + `onnxruntime>=1.19`).

```powershell
# Build the portable ZIP + SHA256SUMS.txt locally from the repo root:
powershell -ExecutionPolicy Bypass -File scripts\build_release.ps1
# Output: dist\release-v2.1.0\FootballAI-win64x.zip

# Or run in hot-reload Tauri dev mode:
cd frontend
npm run tauri:dev
```
> Always build the release binary with `scripts\build_release.ps1` or `npm run tauri -- build --no-bundle` (or pass `-IncludeNsis` to also build the NSIS installer) — running `cargo build --release` directly omits Tauri's `custom-protocol` asset embedding and shows a blank screen if port 3000 is not running.

### Option B — Web Studio (Browser Mode)
```powershell
# Terminal 1 (optional): Ollama
ollama serve

# Terminal 2: FastAPI backend (127.0.0.1:8000)
cd backend
copy ..\.env.example .env      # optional; defaults are safe
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000

# Terminal 3: Next.js Web Studio (127.0.0.1:3000)
cd frontend
npm run dev                    # or: npm run build; npm run start
```
Open **http://127.0.0.1:3000** in your browser. Interactive FastAPI docs: http://127.0.0.1:8000/docs

### Quick API smoke test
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

## Verify / test
Run from the repository root:
```powershell
backend\.venv\Scripts\python.exe scripts\verify_env.py                                    # CUDA / GPU check
backend\.venv\Scripts\python.exe scripts\bench_yolo.py                                    # YOLO image benchmark
backend\.venv\Scripts\python.exe scripts\bench_cv_pipeline.py --video data\football1.mp4  # CV pipeline benchmark
backend\.venv\Scripts\python.exe scripts\bench_llm.py                                     # Qwen benchmark (Ollama running)

cd backend
.\.venv\Scripts\python.exe -m pytest --cov=app                                            # backend unit tests
$env:FAI_RUN_INTEGRATION="1"; .\.venv\Scripts\python.exe -m pytest -m integration         # live GPU + Ollama tests

cd ..\frontend
npm run test:coverage                                                                     # frontend Vitest + RTL suite
npm run typecheck; npm run lint; npm run build; npm run build:desktop

cd src-tauri
cargo fmt --check; cargo test --lib; cargo clippy --all-targets -- -D warnings
```
More detail: [TESTING.md](TESTING.md). Reference hardware measurements (RTX 3050 6 GB / i5-12400F / 16 GB RAM): [HARDWARE_PROFILE.md](HARDWARE_PROFILE.md).

## Troubleshooting
| Symptom | Fix |
|---|---|
| `torch.cuda.is_available()` is False | Reinstall PyTorch using the CUDA `--index-url` matching your NVIDIA driver |
| Blank dark window when opening `football-ai-desktop.exe` | Rebuild with `npm run tauri -- build --no-bundle` (do not use bare `cargo build --release`) |
| `/api/v1/chat` returns 503 | Ollama is not running: start the Ollama app or run `ollama serve` |
| `/api/v1/chat` returns 502 "model not found" | Run `ollama pull qwen3:1.7b` |
| `/api/v1/chat` returns 429 | The single-GPU LLM queue is busy. Retry shortly |
| 400 "Invalid host header" | Use `127.0.0.1` / `localhost`, or add the host to `FAI_ALLOWED_HOSTS` |
| Screen capture shows black frame | Keep the target browser/video window unminimized (some DRM-protected apps block capture) |
| CUDA out of memory | Close GPU-heavy apps, pick the **Low PC** / **Balanced** preset, or unload Qwen: `ollama stop qwen3:1.7b` |

## Documentation
[DEMO_SCRIPT.md](DEMO_SCRIPT.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [ROADMAP.md](ROADMAP.md) · [TASKS.md](TASKS.md) · [CHANGELOG.md](CHANGELOG.md) · [TESTING.md](TESTING.md) · [HARDWARE_PROFILE.md](HARDWARE_PROFILE.md) · [DECISIONS.md](DECISIONS.md)

## Licenses of key components
Ultralytics YOLO: **AGPL-3.0** (see DECISIONS.md D-003) · `lap`: BSD-2-Clause · `python-multipart`: Apache-2.0 · Qwen3: Apache-2.0 · Ollama: MIT · PyTorch: BSD-3 · FastAPI: MIT · OpenCV: Apache-2.0 · Tauri v2: Apache-2.0 / MIT
