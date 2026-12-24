# Changelog

All notable changes to FOOTBALL AI are documented here.

## [0.2.0] - 2026-12-24 (Phase 2 — Computer Vision)
### Added
- **Video Processing Engine (`backend/app/video/`):**
  - `storage.py`: Async streaming upload writer with UUID4 naming, SHA-256 hashing, container magic-byte verification (MP4/MOV/MKV/AVI), strict size cap, path-traversal guard, and cancellation-safe cleanup.
  - `probe.py`: Hardened `ffprobe` metadata prober (`shell=False`, `-protocol_whitelist file`, container/codec allowlists, max 4K/120fps/duration limits).
  - `sampler.py`: Chunked sequential OpenCV decoder using `grab()` for skipped frames and `retrieve()` only on sampled frames (2–5 FPS default).
- **Computer Vision Engine (`backend/app/cv/`):**
  - `pipeline.py`: Lazy-loading `YoloByteTrackAnalyzer` (`yolo11n.pt`, FP16, batch=1, local weights required) with single-pass player-only `BYTETracker` (`lap`) and raw YOLO ball detection preservation.
  - `team.py`: Upper-torso HSV pitch-green masking + CIELAB KMeans (`k=2`) team classifier with singleton-outlier/referee fallback (`team_0`, `team_1`, `unknown`, tagged `estimated`).
  - `heatmap.py`: Normalized `image_normalized` 2D density grid + atomic Unicode-safe OpenCV PNG renderer (`all_players`, `team_0`, `team_1`, `ball`).
  - `worker.py` & `jobs.py`: Isolated worker subprocess (`python -m app.cv.worker`) ensuring FastAPI never imports `torch` and Windows reclaims 100% of CUDA context VRAM; async `JobManager` behind `gpu_limiter` with `llm_limiter`-coordinated `OllamaClient.unload()`.
- **SQLite WAL Storage (`backend/app/storage/`):**
  - `db.py` & `repository.py`: `AnalysisRepository` Protocol + `SQLiteAnalysisRepository` (`BEGIN IMMEDIATE`, `busy_timeout=15000`, composite FK, CHECK constraints, explicit columns, atomic chunk commits, stale-job recovery).
- **REST API (`backend/app/api/videos.py`):**
  - Upload, list/detail videos, submit/list/poll jobs, paginated detections & tracks results, and JSON/PNG heatmap endpoints; cross-site POST CSRF guard in `main.py`.
- **Benchmark & Live Test:**
  - `scripts/bench_cv_pipeline.py` & `backend/tests/integration/test_cv_live.py` verified on `data/football1.mp4`.

## [0.1.0] - 2026-12-23 (Phase 1 — Environment & Foundation)
### Added
- Project scaffold, `.gitignore`, `.env.example`, and documentation suite (`README.md`, `ARCHITECTURE.md`, `ROADMAP.md`, `TASKS.md`, `CHANGELOG.md`, `TESTING.md`, `HARDWARE_PROFILE.md`, `DECISIONS.md`).
- Verification and benchmark scripts:
  - `scripts/verify_env.py`: validates Python 3.11–3.14, PyTorch CUDA availability, FP16 GPU matmul, OpenCV, Ultralytics, FFmpeg, Ollama, and Git.
  - `scripts/bench_yolo.py`: benchmarks Ultralytics YOLO nano models on GPU (latency, FPS, VRAM, optional sampled video test).
  - `scripts/bench_llm.py`: benchmarks local Ollama `qwen3:1.7b` (cold load, warm tok/s, VRAM usage, `keep_alive=0` unload check).
- FastAPI backend (`backend/app/`):
  - `GET /health`: liveness check.
  - `GET /api/v1/system/diagnostics`: concurrent CPU/RAM (`psutil`), GPU/VRAM (`nvidia-ml-py`), Ollama status + running models, queue status, and package versions (without importing `torch`).
  - `POST /api/v1/chat`: local Qwen3 chat with input validation, server-controlled system prompt, `source: "llm_generated"` tagging, bounded FIFO concurrency limiter, and clean 413/422/429/502/503 error mapping.
  - Localhost security hardening: `TrustedHostMiddleware`, explicit non-wildcard CORS allowlist, security headers, 64 KB body-size limit, loopback-enforced `ollama_base_url`, and `trust_env=False` on the Ollama HTTP client.
- Automated test suite (`backend/tests/`): 72 unit tests + 2 live integration tests (97% coverage, `ruff` clean).
