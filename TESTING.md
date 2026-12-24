# Testing

## Layers
| Layer | Location | Needs | Command (from `backend/`) |
|---|---|---|---|
| Unit | `tests/unit` | nothing (Ollama mocked with `httpx.MockTransport` / a fake client, NVML faked) | `.\.venv\Scripts\python.exe -m pytest` |
| Integration (live) | `tests/integration` | Ollama running with `qwen3:1.7b`, GPU | `$env:FAI_RUN_INTEGRATION="1"; .\.venv\Scripts\python.exe -m pytest -m integration` |
| Environment | `scripts/verify_env.py` | GPU | `..\backend\.venv\Scripts\python.exe ..\scripts\verify_env.py` |
| Benchmarks | `scripts/bench_yolo.py`, `scripts/bench_llm.py` | GPU, Ollama | see README |
| Lint | ruff (`pyproject.toml`) | n/a | `.\.venv\Scripts\ruff.exe check app tests ..\scripts` |
| E2E (UI) | n/a | Phase 5 (Playwright) | n/a |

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

## Results log
| Date | Suite | Result |
|---|---|---|
| 2026-12-22 | unit (Phase 1 first GREEN) | 46 passed, 2 skipped, coverage 96 % |
| 2026-12-23 | unit + live integration (`FAI_RUN_INTEGRATION=1`) | 74 passed, 0 warnings, coverage 97 %, `ruff` clean |
| 2026-12-24 | Phase 2 unit + live GPU CV (`tests/unit` + `test_cv_live.py`) | **119 passed, 0 warnings, coverage 87 %**, `ruff` clean (13.49 s) |
| 2026-12-24 | `scripts/bench_cv_pipeline.py` on `data/football1.mp4` | 640 / 960 / 1280 verified (18.3–31.2 sampled fps, 40.3–51.8 MB peak Torch VRAM) |
