# FOOTBALL AI — Final University Demo Script (`v2.0.0`)

A repeatable **8–10 minute** live presentation walkthrough for the local-first **FOOTBALL AI** platform (`v2.0.0`), designed for a single Windows workstation with an NVIDIA RTX 3050 6 GB GPU and zero paid APIs.

---

## 1. Five-Minute Pre-Demo Checklist

Run these checks **before** presenting so the demo is fast and survives unstable campus Wi-Fi:

1. **Start & pre-warm Ollama (`qwen3:1.7b`):**
   - Cold loading from disk took **~48 s** on the reference machine; warming once keeps subsequent reloads at **~2.5 s** and warm generation at **~103 tok/s**.
   ```powershell
   ollama serve
   ollama run qwen3:1.7b "Reply OK"
   ```
2. **Verify sample clip & pre-synced football data (offline-safe):**
   - Confirm `data\football1.mp4` exists (30 s, 1080p clip for both batch CV and live replay).
   - Confirm OpenFootball data is already synced in `data\football_ai.db` (if not, sync once in `/football` before the demo). Everything after sync runs **100% offline**.
3. **Check GPU VRAM headroom:**
   - Close heavy GPU apps (games, extra video tabs, editors with GPU acceleration).
   - Desktop WDDM uses ~0.6–1.2 GB; `qwen3:1.7b` uses ~1.4 GB; `yolo11n.pt` FP16 uses ~40–52 MB Torch VRAM (~0.5 GB total CUDA context).
4. **Optional live screen capture target:**
   - Open a legal football clip or highlight video in a browser window and keep it **unminimized** (it can sit *behind* FOOTBALL AI; `PrintWindow` still captures it).
5. **Quick recovery commands (keep handy):**
   | Issue | Recovery |
   |---|---|
   | Ollama unreachable (`503`) | Start Ollama app or run `ollama serve` |
   | GPU VRAM tight | Click **Stop Session** on `/live`, or run `ollama stop qwen3:1.7b` |
   | Campus Wi-Fi down | Skip external sync & update check; all local data, CV, live replay, and Qwen3 still work |
   | Screen capture shows black | Keep target window unminimized; avoid DRM-protected streaming services |

---

## 2. Live Presentation Script (8–10 Minutes)

### Act 1 — Launch, Architecture & Hardware Telemetry (1.5 min)
1. Launch `football-ai-desktop.exe` (or open `http://127.0.0.1:3000` in web mode).
   - **Talking point:** Tauri v2 native shell (~9–10 MB, zero FS/shell/HTTP plugin privileges) automatically attaches to or starts the local FastAPI backend (`backend\.venv` Python 3.13, zero PyTorch imported in the API process) under a Win32 Job Object (`KILL_ON_JOB_CLOSE`).
2. Open **Command Center (`/`)** and switch language briefly (**EN → VI → JA → EN**) to show full i18n in the matte **Tactical Press Room** UI.
3. Open **System Telemetry (`/system`)**:
   - Point out live NVML **GPU VRAM**, **Ollama `qwen3:1.7b`**, **SQLite WAL + FTS5 RAG index**, and bounded single-GPU queues (`llm`, `gpu`, `football_sync`).
   - Click the bottom-left sidebar **`v2.0.0` · Check for updates** card to open the inline popover (`Installed v2.0.0`, manual **`Check for updates`**, and **`Other versions`** link — strictly opt-in, zero background network calls or auto-installs).

### Act 2 — Keyless Football Data & Deterministic Stats (1.5 min)
1. Open **Football Data Hub (`/football`)**.
   - Show the 3 keyless collectors (**OpenFootball CC0**, **StatsBomb Open Data**, **TheSportsDB free tier**) plus optional `football-data.org` v4 key support.
   - Toggle **Computed vs Upstream** standings and switch `total` / `home` / `away`.
   - **Talking point:** Every record carries source provenance (`source_name`, `source_url`, `retrieved_at`). Computed tables are deterministically derived from match rows with knockout stages excluded — zero LLM math.
2. Click any match scoreline to open **Match Center (`/matches/detail?id=...`)** to show **Dixon-Coles Poisson + Elo Win/Draw/Loss probabilities (`computed`)**, plus **StatsBomb Open Data events** (comparison bars, SVG 120×80 shot map, filterable timeline) when synced for a supported match. Open a team page for **form, home/away splits, and same-source H2H**.

### Act 3 — Batch Video & Computer Vision Lab (2 min)
1. Open **Video & CV Lab (`/videos`)** and select `football1.mp4` (or upload a short MP4 clip).
2. Click **Analyze** (`yolo11n.pt`, `imgsz=640`, `5.0 FPS` sampling).
   - **Talking point:** Runs in an **isolated subprocess** (`python -m app.cv.worker`) so FastAPI stays ~70–100 MB RSS and Windows reclaims 100% of CUDA context VRAM when the job exits. Fast-moving balls are kept as raw YOLO detections outside ByteTrack's IoU gate so tracking does not drop them.
3. Open the completed job (`/videos/job?id=...`):
   - Inspect **PNG Blob + interactive 32×18 JSON heatmaps** (`all_players`, `team_0`, `team_1`, `ball`).
   - Highlight the **Provenance badges** (`measured` counts vs `estimated` `image_normalized` CIELAB team clusters) and **Unavailable Metrics** panel (explicitly disclosing low broadcast ball recall and absence of pitch homography).
   - Show the **user-confirmed Match Link** connecting the CV clip to a real match record.

### Act 4 — Live Stream Studio & Window Capture (2 min)
1. Open **Live Studio (`/live`)**.
2. Point out the **4 hardware presets** (`Low PC: 2 FPS/480px`, `Balanced: 5 FPS/640px`, `High: 15 FPS/640px`, `Ultra: 30 FPS/960px`) covering **1–30 FPS**.
3. Run **File Replay** on the built-in `football1.mp4` demo (or select **Screen** → pick an unminimized browser/video window for Discord-style `PrintWindow` capture).
   - Show the live annotated preview (`image/jpeg` magic-byte-verified Blob URLs), **SSE Live** indicator, **dropped frames** (1-slot latest-frame mailbox keeps RAM flat), and **rolling 32×18 spatial heatmap**.
4. Click **Stop Session** — note instant worker teardown and VRAM release.

### Act 5 — Grounded RAG Chat, Live Honesty Demo & Two-Layer Reports (2–3 min)
1. Open **Grounded AI Chat (`/chat`)** in **RAG Grounded** mode.
   - **Prompt 1 (grounded factual query):**
     > `"Summarize Arsenal's recent league form and standings from the synced data."`
     - Point out inline clickable **`[E#]` citations** linking directly to SQLite records and the `<evidence_...>` user-context isolation preventing prompt injection.
   - **Prompt 2 (LIVE HONESTY / ABSTENTION DEMO):**
     > `"What was the ball possession percentage and total kilometers run by each player in football1.mp4?"`
     - **Expected output:** Immediate **Deterministic Abstention** banner (~1–2 ms, before even calling the LLM!) explaining that possession %, meters/km run, speed (m/s), passes, and xG cannot be honestly computed without calibrated pitch homography and event tracking.
     - **Talking point:** Small local LLMs hallucinate if left unconstrained. Rather than inventing convincing numbers, FOOTBALL AI enforces deterministic pre-LLM abstention and post-LLM citation/CV validation.
2. Open **Reports & Search (`/reports`)**:
   - Generate or open a **Combined Match + CV Report**.
   - Show **Layer 1** (instant deterministic structured facts, quality warnings, unavailable metrics) vs **Layer 2** (opt-in low-temperature `qwen3:1.7b` narrative that never overwrites an existing report if Ollama is offline).

### Closing Q&A (30 s)
- Close the Tauri window (`X`) and note clean graceful shutdown (`PeekNamedPipe` + Win32 Job Object) leaving **zero orphaned Python/CUDA processes**.

---

## 3. Honest Limitations & Licensing Summary

Every limitation below is grounded in measured project benchmarks on the reference workstation (i5-12400F, 16 GB RAM, RTX 3050 6 GB, Windows 11):

| Area | Honest Limitation | Mitigation in v1.0.0 |
|---|---|---|
| **Broadcast small-ball recall** | Generic COCO `yolo11n.pt` detects the small broadcast ball on only **2.0%** (`640px`) to **8.6%** (`1280px`) of sampled frames in `football1.mp4`. | Decoupled raw ball detections outside ByteTrack; ball proximity analytics strictly gated at `ball_detection_ratio >= 15%`. |
| **No pitch homography** | Coordinates are uncalibrated `image_normalized` screen coordinates, **not** pitch meters. | Explicitly withheld metrics: possession %, km run, sprint speed (m/s), pass networks, and xG. Enforced in both UI and RAG abstention guard. |
| **Tracking & team clustering** | ByteTrack IDs fragment across camera cuts and occlusions; CIELAB KMeans (`k=2`) jersey clustering is unsupervised and can confuse referees, goalkeepers, or shadowed kits. | Tagged `estimated` / `unknown`; rolling LRU cap (120 tracks) bounds drift; raw track fragmentation reported transparently. |
| **Small local LLM (`qwen3:1.7b`)** | Ungrounded `qwen3:1.7b` gave inaccurate tactical definitions in Phase 1 testing; first cold disk load takes **~48 s**. | Default chat uses SQL-first hybrid RAG + FTS5 + CPU trigram vectors with deterministic abstention and citation checks; `llm_generated` tag applied everywhere. |
| **Single-GPU serialization** | RTX 3050 6 GB runs at most **1 heavy GPU job** (LLM or CV/Live) at a time with optional Ollama VRAM unload (`keep_alive=0`). | Bounded FIFO concurrency limiters return clean `429` backpressure when busy; FastAPI never imports `torch`. |
| **Localhost single-user trust** | No multi-user authentication, user accounts, or TLS termination. Bound strictly to `127.0.0.1`. | `TrustedHostMiddleware`, explicit CORS allowlist, cross-site CSRF `403` guard, streaming body caps, SSRF protections; PostgreSQL + `pgvector` deferred to a future server profile. |
| **Windows capture & DRM** | `PrintWindow` requires the target window to be unminimized; DRM-protected browser streams may render black frames. | Documented in UI hints and troubleshooting table. |
| **Packaging & SmartScreen** | NSIS installer packages the **lightweight Tauri desktop shell** only (~10 MB); `backend\.venv` (PyTorch CUDA, several GB) and Ollama stay local prerequisites. Installer is unsigned. | Clear attach-mode instructions if launched outside the repo; SHA-256 checksums published with release artifacts (`SHA256SUMS.txt`). |
| **Open-source licensing (`D-003`)** | Ultralytics YOLO is **AGPL-3.0**. | Fine for local/academic/open-source use; closed-source commercial redistribution would require an Ultralytics Enterprise license or switching to an Apache-2.0 detector (e.g., RT-DETR, YOLOX). |
| **Build/test-time npm advisories** | `npm audit` reports advisories in `postcss` (nested inside `next@15.5.31` build tooling) and dev-only `vitest@3`/`jsdom@26` packages; fixes require breaking major upgrades. | Neither runs inside the desktop WebView2 bundle or processes untrusted CSS (`D-023`); tracked for a future major upgrade. |
