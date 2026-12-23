# Architecture

## Principles
- **Local-first:** every inference runs on the local GPU/CPU. The Internet is used only for football data (Phase 3+).
- **Single-GPU discipline:** at most one heavy GPU job at a time, enforced in code (limiters) and in Ollama (`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`).
- **The LLM interprets, CV measures:** a text-only LLM never "watches" video. The CV pipeline produces structured data, which is passed to the LLM. Outputs are tagged as `measured`, `estimated` or `llm_generated`.
- **Independent modules with clear interfaces.** The API layer depends on protocols (e.g. `LLMClient`), not concrete classes.
- **Bound to 127.0.0.1.** Nothing is exposed publicly.

## Phase 1 component view
```mermaid
flowchart LR
    subgraph Client
        U["curl / browser / future Next.js + Tauri"]
    end
    subgraph Backend["FastAPI (127.0.0.1:8000)"]
        MW["Middleware: TrustedHost, CORS, body-size, security headers, request log"]
        H["/health"]
        D["/api/v1/system/diagnostics"]
        C["/api/v1/chat"]
        L["ConcurrencyLimiter: llm (1 + queue 4), gpu (1 + queue 8)"]
        OC["OllamaClient (httpx, trust_env=False)"]
        SM["system_monitor (psutil)"]
        GM["gpu_monitor (NVML)"]
    end
    subgraph Local
        O["Ollama 127.0.0.1:11434 / qwen3:1.7b Q4_K_M"]
        G["RTX 3050 6 GB"]
    end
    U --> MW --> H
    MW --> D --> SM
    D --> GM --> G
    D --> OC
    MW --> C --> L --> OC --> O --> G
```

## Backend layout (`backend/app`)
| Module | Responsibility |
|---|---|
| `main.py` | `create_app()` factory: lifespan (client + limiters), middleware, routers |
| `config.py` | `Settings` (pydantic-settings, `FAI_` env prefix). Validates limits and keeps the Ollama URL on loopback |
| `logging_config.py` | Root logging setup. Chat content is never logged |
| `api/health.py` | Liveness |
| `api/system.py` | Diagnostics: CPU/RAM, GPU/VRAM (NVML), Ollama version + loaded models, queue state, package versions (torch is never imported in the API process) |
| `api/chat.py` | Chat schema validation (roles user/assistant only, size limits), server-side system prompt, limiter, error mapping 429/502/503 |
| `services/ollama_client.py` | `LLMClient` protocol + `OllamaClient` (non-streaming `/api/chat`, `/api/version`, `/api/ps`) |
| `services/limiter.py` | FIFO direct-handoff concurrency limiter with a queue cap and wait timeout |
| `services/gpu_monitor.py` | NVML snapshot, serialized with a lock, never raises |
| `services/system_monitor.py` | psutil snapshot |

## Error mapping (chat)
| Condition | HTTP |
|---|---|
| Invalid input (roles, sizes, last message not from the user, non-JSON body) | 422 |
| Body > 64 KB | 413 |
| Host header not in allowlist | 400 |
| LLM queue full or wait timeout | 429 |
| Ollama returned an error (e.g. model missing) | 502 |
| Ollama unreachable / timeout | 503 |

## GPU memory policy
- Desktop apps (Windows WDDM) already use about 0.6–1.2 GB of the 6 GB.
- Qwen3 1.7B Q4 (`num_ctx=2048`) uses ~1,398 MiB model VRAM (~1.63 GB total GPU delta including runtime overhead; see `HARDWARE_PROFILE.md`). YOLO11n with FP16 at 640 uses ~40 MB in PyTorch allocations (plus ~300–500 MB of CUDA context).
- Both fit under 6 GB, and `keep_alive=0` is verified to free Qwen VRAM; Phase 2 video jobs will take the `gpu` limiter and can unload Qwen before long batch runs.

## Planned modules (later phases)
Video Processing Engine, CV Engine, Football Data Engine (PostgreSQL + pgvector), Intelligence Engine, a durable job queue, Next.js frontend, Tauri desktop app. See ROADMAP.md.
