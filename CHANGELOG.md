# Changelog

All notable changes to FOOTBALL AI are documented here.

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
