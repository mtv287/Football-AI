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

### 3. Local LLM Benchmark (`scripts/bench_llm.py`)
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

## Observed Limitations & Tuning Guidance
1. **Cold load spike:** The very first Ollama load after a reboot/cold cache took ~48 s; `FAI_OLLAMA_TIMEOUT_S=120` accommodates this safely. Subsequent reloads from OS cache take ~2.5 s.
2. **VRAM accounting on Windows WDDM:** NVML `mem.used` reports ~140 MiB more than `nvidia-smi` (includes driver-reserved memory), while `vram_free_mb` matches `nvidia-smi` within 1 MiB.
3. **1.7B model factual accuracy without RAG:** During live API testing with `think=false`, `qwen3:1.7b` gave an inaccurate definition of "false nine". Keep responses tagged `source: "llm_generated"` and do not rely on ungrounded 1.7B weights for football facts — Phase 4 RAG + structured CV/DB context is required. Larger quantized models (e.g., 4B Q4) may be evaluated later once Phase 2 VRAM budgets are measured.
4. **VRAM headroom:** With ~900 MiB desktop baseline + ~1,630 MiB Qwen3 (`~2.5 GB` total), ~3.6 GB remains free — enough for YOLO nano (~0.5 GB with CUDA context), though Phase 2 will still enforce the single-GPU limiter and unload Qwen (`keep_alive=0`) before long video batch jobs.
