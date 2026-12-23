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
- **API:** health, diagnostics (Ollama up/down), chat success, server-side system prompt, 422 validation cases (roles, blank, size, total size, non-JSON), 413 body cap, 400 untrusted host, 429 queue full/timeout, 502/503 mapping, security headers, docs toggle, CORS allowlist, lifespan closes the client.

## Results log
| Date | Suite | Result |
|---|---|---|
| 2026-12-22 | unit (first GREEN) | 46 passed, 2 skipped, coverage 96 % |
| 2026-12-23 | unit (after review fixes) | 72 passed, 2 skipped, coverage 97 % |
| 2026-12-23 | unit + live integration (`FAI_RUN_INTEGRATION=1`) | **74 passed, 0 warnings, coverage 97 %**, `ruff` clean |
| 2026-12-23 | live HTTP smoke (`127.0.0.1:8000`) | `/health` 200, `/api/v1/system/diagnostics` matches `nvidia-smi`, `/api/v1/chat` 200 (106.2 tok/s warm) & 503 when Ollama stopped |
| 2026-12-23 | `scripts/verify_env.py` | 7/7 `[PASS]` (Python 3.13.6, CUDA 13.2, FP16 0.19 ms, cv2, ultralytics, ffmpeg, ollama, git) |
