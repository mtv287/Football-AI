# Hardware Profile & Benchmarks

Verified on **2026-12-22 / 2026-12-23**.

## Machine Specification
| Component | Verified Value | Notes |
|---|---|---|
| OS | Microsoft Windows 11 Home 64-bit (Build 26200) | PowerShell 5.1 |
| CPU | 12th Gen Intel Core i5-12400F (6 cores / 12 threads, 2.5 GHz base) | Good headroom for decoding & FastAPI |
| RAM | 15.8 GB (16,194 MiB) total | 4.5–6.5 GB free during normal desktop use; close heavy apps before video jobs |
| GPU | NVIDIA GeForce RTX 3050 **6 GB** (6,144 MiB, Ampere SM 8.6, 70 W TDP) | Desktop WDDM uses ~0.6–1.2 GB at idle; ~4.9–5.4 GB usable |
| NVIDIA Driver | 621.24 (CUDA UMD 13.5, WDDM) | No separate CUDA Toolkit (`nvcc`) needed |
| Disk Free | `C:` 158.5 GB · `E:` 100.9 GB · **`F:` 322.9 GB** | Repo on `F:\FootballAI`, Ollama models on `F:\AI\ollama-models` |

## Runtime Versions
- Python: `3.13.6` (venv at `backend\.venv`; system default `python` is `3.15.2` — do not use for PyTorch)
- PyTorch: `2.16.0+cu132` / `torchvision 0.29.2+cu132` (CUDA `13.2`, cuDNN `9.28.1.4`)
- Ultralytics: `8.4.253` · OpenCV: `5.1.0.95` · FFmpeg: `9.1-full_build`
- FastAPI: `0.168.4` · Uvicorn: `0.58.0` · Pydantic: `2.14.4`
- Ollama: `0.40.25` (CUDA backend, `qwen3:1.7b` Q4_K_M, `1,296 MB` on disk)
- Git: MinGit `2.56.1.windows.2` · Rust/Cargo: `1.100.0` (ready for Phase 5 Tauri)

## Measured Benchmarks

### 1. CUDA Smoke Benchmark (`scripts/verify_env.py`)
- FP16 `1024x1024` matmul (mean of 20 after 3 warm-up runs): **0.19–0.23 ms** on `cuda:0`.

### 2. YOLO Nano GPU Benchmark (`scripts/bench_yolo.py`)
Settings: `imgsz=640`, `batch=1`, FP16 (`quantize=16`), 100 iterations after 5 warm-up runs, bundled `zidane.jpg`.

| Model | Mean E2E (ms) | P50 E2E (ms) | Inference (ms) | FPS Equiv. | Persons Detected | Peak Torch VRAM (MB) |
|---|---:|---:|---:|---:|---:|---:|
| `yolo11n.pt` | **14.92** | **14.07** | 10.93 | **67.0** | 2 | 40.3 |
| `yolo26n.pt` | 16.18 | 15.32 | 11.42 | 61.8 | 2 | 41.0 |

> Note: These are single-image timings without video decoding, tracking, or team classification overhead. Phase 2 must benchmark full video pipelines (decode + detect + ByteTrack + color clustering) at 2–5 FPS sampling on real match footage.

### 3. Phase 2 Full Video CV Pipeline Benchmark (`scripts/bench_cv_pipeline.py`)
Sample clip: `F:\FootballAI\data\football1.mp4` (`1920x1080`, H.264, `60.0 fps`, `30.017 s`, `2,057` frames, `23.78 MB`).
Pipeline: `cv2.VideoCapture.grab()` sequential sampling at `5.0 FPS` (`151` frames) + `yolo11n.pt` FP16 (`player_conf=0.25`, `ball_conf=0.15`) + player-only ByteTrack (`lap`) + raw YOLO ball detections + HSV-masked CIELAB KMeans teams + atomic SQLite WAL writes + 4 rendered PNG heatmaps.

| `imgsz` | Wall Time | Sampled FPS | Peak Torch VRAM | Player Dets | Ball Dets (Frames) | Ball Ratio | Player Tracks | Team Split (`t0 / t1 / unk`) |
|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `640` (default) | 8.27 s (1st run) | 18.26 | **40.3 MB** | 848 | 4 (3) | 2.0 % | 107 | 58 / 40 / 9 |
| `960` | **4.84 s** | **31.20** | **44.4 MB** | 1,337 | 8 (8) | 5.3 % | 147 | 80 / 58 / 9 |
| `1280` | 5.21 s | 28.98 | **51.8 MB** | 1,611 | **13 (13)** | **8.6 %** | 162 | 98 / 54 / 10 |

- End-to-end live API test (`test_cv_live.py`: HTTP upload + `ffprobe` + isolated subprocess worker + SQLite + 4 heatmaps @ `640`): **10.21 s** total; FastAPI never loads `torch` or CUDA context.
- GPU VRAM across consecutive benchmark runs: `1,219 MiB → 1,219 MiB` (zero VRAM leak).
- **Ball recall note:** Generic COCO `yolo11n.pt` detects the small broadcast football on only `2.0%` (`640`) to `8.6%` (`1280`) of sampled frames — decoupling raw ball detections from ByteTrack lifted detections from `0` (dropped by ByteTrack's IoU gate) to `13` @ `1280`, and higher ball recall in future phases will require a football-fine-tuned detector or tiled small-object pass.

### 4. Local LLM Benchmark (`scripts/bench_llm.py`)
Model: `qwen3:1.7b` (Q4_K_M), `num_ctx=2048`, `think=false`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`.

| Metric | Measured Value |
|---|---:|
| Cold load time (first load from disk) | 48.05 s (1st prompt wall time: 99.79 s) |
| Reload time from OS page cache (via `/api/v1/chat`) | 2.64 s total (86.3 tok/s) |
| Warm generation speed (mean of 2 prompts) | **103.2 tok/s** (99.9 – 106.4 tok/s) |
| Warm API round-trip (`/api/v1/chat`, 85 tokens) | **830.7 ms** (106.2 tok/s) |
| Model VRAM reported by `/api/ps` | 1,398 MiB (100% GPU offloaded) |
| GPU VRAM delta (before load → loaded → after `keep_alive=0`) | 903 MiB → **2,537 MiB** → 1,009 MiB (`unload_frees_vram: true`) |
| Backend FastAPI process RSS | 57.9 MB idle / 84.0 MB active (torch not imported) |

### 5. Phase 6 Live Stream Real-Time Replay Benchmark (`data/football1.mp4` via `football-ai-desktop.exe`)
Source: `data/football1.mp4` (`1920x1080`, `60 fps`, `30.02 s`, `file_replay`, `loop=true`) paced at `1.0x` real time, sampled at `3.0 FPS`, `imgsz=640`, FP16 `yolo11n.pt` + ByteTrack + online `RollingTeamClassifier` + `32×18` rolling heatmaps + `640px` Q75 annotated JPEG + live SSE (`Origin: http://tauri.localhost`).

| Metric | Measured Value |
|---|---|
| Target / Effective Sampled FPS | `3.00` target → **`2.91–2.92` effective FPS** steady-state across loop wrap |
| Warm Per-Frame Inference EMA (`640px` FP16) | **`20.3 – 22.7 ms`** (after cold CUDA init) |
| Peak Torch VRAM inside `app.live.worker` | **`40.3 MB`** (~360–530 MiB total WDDM CUDA context delta) |
| Annotated Preview JPEG Size (`640x360`, Q75) | **`55.1 – 55.5 KB`** |
| Dropped Capture Frames (60 FPS → 3 FPS mailbox) | `1,873 – 1,979` dropped over ~34 s (1-slot mailbox, O(1) RAM) |
| FastAPI Process RSS (during live stream) | **`75.0 → 77.8 MB`** (flat; `torch` never imported) |
| Isolated Worker Process RSS (PyTorch + CUDA + OpenCV) | `~1.47 → 1.57 GB` steady across 30 s loop wrap |
| Mid-Stream Tauri `WM_CLOSE` Teardown (SSE + CUDA active) | **`1.39 s`** desktop exit / **`1.40 s`** full tree clean (**0 orphaned processes**) |

### 6. Phase 7 Profiling, Concurrency & Bundle Audit (`scripts/bench_phase7_profile.py`)
Snapshot copy of `data/football_ai.db` (`10.0 MB` WAL, `793` RAG docs), mocked Ollama (`80 ms` chat latency) to isolate backend/SQLite/queue overhead:

| Metric | Measured Value | Notes |
|---|---|---|
| `KnowledgeIndexer.rebuild_all()` (cold / delta) | **`83.6 ms`** / **`82.6 ms`** | `0` docs upserted on unchanged delta |
| `HybridRetriever.retrieve()` (p50 / p95) | **`26.7 ms`** / **`34.8 ms`** | FTS5 BM25 + float64 trigram cosine |
| `GET /api/v1/system/diagnostics` (p50 / 5× concurrent) | **`15.4 ms`** / **`78.8 ms`** | All 5 concurrent calls `200 OK` |
| Multi-client contention (8 chat bursts + 6 DB reads) | **`517.3 ms`** wall | Exact **`5 × 200` + `3 × 429`** FIFO backpressure; **6/6 reads `200`**, zero DB locks |
| FastAPI RSS (start → end of load burst) | `68.2 MB → 104.4 MB` | `torch_loaded: false` |
| SQLite `EXPLAIN QUERY PLAN` | All 4 indexed | `idx_matches_kickoff_id`, `idx_standings_league_type_pos`, `rag_docs_fts`, `idx_detections_job_frame_id` |
| Static `frontend/out/` export | **`1.55 MB`** (`63` files) | `1.19 MB` total JS across all routes; largest chunk `213.9 KB` (`framework-*.js`) |

## Observed Limitations & Tuning Guidance
### 7. `v2.0.0` Live Screen Capture Backend Benchmark (`scripts/bench_screen_capture.py`)
Measured on Windows 11 Build 26200 + RTX 3050 (`1920x1032` window & primary monitor, 40 frames @ 30 FPS deadline pacing):

| Target / Backend | Frames OK | Mean Read (ms) | P50 Read (ms) | Effective FPS |
|---|---:|---:|---:|---:|
| Primary Monitor (`WGC`, `windows-capture`) | 40/40 | **0.05** | **0.01** | **30.0** |
| Primary Monitor (`ImageGrab` fallback) | 40/40 | 29.87 | 28.98 | 28.0 |
| Window (`WGC`, `windows-capture`) | 40/40 | **0.05** | **0.02** | **30.0** |
| Window (buffer-reused `PrintWindow`) | 40/40 | 29.71 | 28.90 | 27.6 |

## Observed Limitations & Tuning Guidance
1. **Cold load spike:** The very first Ollama load after a reboot/cold cache took ~48 s; `FAI_OLLAMA_TIMEOUT_S=120` accommodates this safely. Subsequent reloads from OS cache take ~2.5 s.
2. **VRAM accounting on Windows WDDM:** NVML `mem.used` reports ~140 MiB more than `nvidia-smi` (includes driver-reserved memory), while `vram_free_mb` matches `nvidia-smi` within 1 MiB.
3. **1.7B model factual accuracy without RAG:** During live API testing with `think=false`, `qwen3:1.7b` gave an inaccurate definition of "false nine". Keep responses tagged `source: "llm_generated"` and do not rely on ungrounded 1.7B weights for football facts — Phase 4 RAG + structured CV/DB context is required. Larger quantized models (e.g., 4B Q4) may be evaluated later once Phase 2 VRAM budgets are measured.
4. **VRAM headroom:** With ~900 MiB desktop baseline + ~1,630 MiB Qwen3 (`~2.5 GB` total), ~3.6 GB remains free — enough for YOLO nano (~0.5 GB with CUDA context), though Phase 2 will still enforce the single-GPU limiter and unload Qwen (`keep_alive=0`) before long video batch jobs.
