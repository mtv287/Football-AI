# Roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Environment & foundation: CUDA, YOLO, Ollama/Qwen, FastAPI, health, diagnostics, chat, tests | **Completed (2026-12-23)** |
| 2 | Computer vision: detection pipeline, players/ball, ByteTrack, team classification, video upload, results storage, heatmaps | Not started |
| 3 | Football data: DB design (PostgreSQL + pgvector), permitted free sources, collectors, normalization with source + timestamp, update jobs, APIs | Not started |
| 4 | Football intelligence: statistics engine, CV integration, tactical/player/team analysis, RAG, chatbot grounding, match reports | Not started |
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

## Phase 2 entry notes
- Need sample football footage (a user-provided, legally usable clip) for realistic benchmarks.
- Pick a nano detector using ball recall on real footage (COCO "sports ball" is weak on small, distant balls; fine-tuning will probably be needed).
- Design a durable job table (SQLite first) for video jobs. Process video in chunks at 2–5 FPS sampling.
