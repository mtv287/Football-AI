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

## Phase 3 — Football Data (Pending / Next)
- [ ] Decide PostgreSQL + pgvector local setup (native Windows vs. Docker) and design normalized football schema
- [ ] Implement PostgreSQL `AnalysisRepository` + football data repository (leagues, teams, players, matches, standings, statistics)
- [ ] Research & integrate permitted free football data APIs/datasets with mandatory `source` and `retrieved_at` provenance
- [ ] Build data normalizers, scheduled/manual refresh jobs with rate-limit backoff, and Football Data REST APIs
- [ ] Add unit & integration tests (mocked HTTP + live DB schema tests) and review

## Later Phases (Backlog)
- [ ] Phase 4: Football Intelligence Engine (stats, tactical analysis, RAG, grounded chatbot, match reports)
- [ ] Phase 5: Web (React/Next.js/TypeScript) & Desktop (Tauri)
- [ ] Phase 6: Live stream ingestion & real-time sampled analysis
- [ ] Phase 7: Optimization, security hardening, packaging & release
