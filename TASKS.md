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

## Phase 2 — Computer Vision (Pending / Next)
- [ ] Obtain a legally usable sample football video clip for realistic benchmarks
- [ ] Design CV Engine module (`backend/app/cv/`) with clean interfaces and structured detection schemas
- [ ] Implement video upload endpoint + FFmpeg/OpenCV metadata extraction and 2–5 FPS frame sampler
- [ ] Integrate YOLO nano player & ball detection + ByteTrack multi-object tracking (chunked processing, GPU limiter, optional Ollama unload)
- [ ] Implement basic team classification (jersey color clustering) and pitch/player heatmaps
- [ ] Persist video jobs and detection results (SQLite prototype for job queue & results)
- [ ] Benchmark full video pipeline (FPS, RAM, VRAM, ball detection recall) and add unit + integration tests

## Later Phases (Backlog)
- [ ] Phase 3: Football Data Engine (PostgreSQL + pgvector, permitted free sources, provenance + timestamps, update jobs, APIs)
- [ ] Phase 4: Football Intelligence Engine (stats, tactical analysis, RAG, grounded chatbot, match reports)
- [ ] Phase 5: Web (React/Next.js/TypeScript) & Desktop (Tauri)
- [ ] Phase 6: Live stream ingestion & real-time sampled analysis
- [ ] Phase 7: Optimization, security hardening, packaging & release
