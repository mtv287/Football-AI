# Changelog

All notable changes to FOOTBALL AI are documented here.

## [3.1.4] - 2027-01-01 (Cancel/Delete CV Jobs, Resume Telemetry Accumulation & Lower-Edge Pitch Mask)
### Added
- **Cancel / Delete CV Jobs (`DELETE /api/v1/jobs/{job_id}`, `/videos`, `/videos/job`):**
  - Added `list_heatmap_relpaths_for_job()` and `delete_job()` in `backend/app/storage/repository.py`, `JobManager.delete()` in `backend/app/cv/jobs.py` (cancels active/queued tasks safely without overwriting status after delete), and `DELETE /api/v1/jobs/{job_id}` in `backend/app/api/videos.py` (removes orphaned heatmap PNGs & DB rows atomically via CASCADE/RAG triggers so accidental jobs no longer get stuck or block video relink/delete).
  - Added `deleteJob()` in `frontend/src/lib/api.ts`, EN/VI/JA strings in `frontend/src/lib/i18n.ts`, and confirm-guarded **Cancel / Delete** buttons in `frontend/src/app/videos/page.tsx` and `frontend/src/app/videos/job/page.tsx`.
### Fixed
- **Resume Telemetry Accumulation (`backend/app/cv/ball_tracker.py`, `backend/app/cv/pipeline.py`):**
  - Added `BallTemporalFilter.load_stats()` and saved/restored `elapsed_s` and `ball_filter_stats` in `checkpoint_json` so resumed CV jobs report accurate cumulative `elapsed_s`, `processing_fps`, and all 9 `BallFilterStats` counters.
- **Unexpanded Lower Court Edge (`backend/app/cv/pitch_mask.py`):**
  - Kept `_expand_hull_from_centroid()` expanding upper/side edges outward (`0.04`) while leaving the lower court edge (`dy > 0.0`) unexpanded so substitutes and coaches standing just below the touchline are not pulled into the mask.
- Added targeted tests (`backend/tests/unit/test_v314_features.py`, `frontend/src/components/__tests__/V314Features.test.tsx`) and bumped all 5 manifests and `scripts/build_release.ps1` to **`3.1.4`**.

## [3.1.3] - 2026-12-31 (Dynamic Pitch Mask Surface Ranking, Runner-Up Fallback & Futsal Ball Gate)
### Fixed
- **Dynamic Pitch Mask Surface Ranking & Runner-Up Fallback (`backend/app/cv/pitch_mask.py`):**
  - Added lower-frame weighted ranking (`_surface_rank_score()`: `0.35 * full_frac + 0.65 * lower_frac` for `y > 0.35`) in `_rank_court_surface_candidates()` so upper-frame green curtains, banners, and stadium seats cannot outrank the active playing surface below.
  - Evaluated `wood` via `_merge_wood_shadow_glare()` during candidate ranking (keeping raw `wood_frac >= 0.12` eligibility to match v3.1.2 and prevent warm-strip bleed into gray concrete or white shirts, without regressing grass, blue/cyan, or gray courts).
  - Updated `extract_dynamic_pitch_mask()` to iterate eligible candidates in descending score order via `_evaluate_surface_candidate()`, automatically falling back to the runner-up surface (e.g., `green` → `wood` / `blue_cyan`) when the top candidate fails a `crowd_guard` instead of aborting with `valid=False`.
  - Preserved candidate eligibility gating on full-frame `surface_frac >= 0.12` (so upper-frame banners still trip `crowd_guard:upper_frame_hull`), kept gray fallback disabled when chromatic candidates exist, and preserved all 4 crowd-hull guards, `DEFAULT_HULL_EXPAND_MARGIN` (`0.04`), and interior-hole integrity (`seed_mask = cv2.bitwise_and(cleaned, outer_mask)`).
### Changed
- **Futsal Small/Motion-Blurred Ball Size Gate (`backend/app/cv/ball_tracker.py`):**
  - Relaxed `min_area_ratio` (`0.00003 → 0.000018`) and aspect ratio (`0.55–1.80 → 0.48–2.10`) to recover small/motion-blurred futsal balls at `1280px` while keeping `max_area_ratio` (`0.0045`), player head/torso overlap suppression, velocity/jump bounds, Kalman smoothing, and all 9 `BallFilterStats` provenance keys unchanged.
- Added targeted unit tests (`backend/tests/unit/test_v313_features.py`) and updated `test_v312_features.py` version assertion to `>= (3, 1, 2)`.
- Bumped version to **`3.1.3`** across all 5 manifests, workspace lockfile entries, and `scripts/build_release.ps1` (`dist\release-v3.1.3\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [3.1.2] - 2026-12-31 (Indoor Wood Court Pitch Mask, Replay Overlay Layout & Auto-Verify Runtimes)
### Fixed
- **Dynamic Pitch Mask Splitting Shadowed/Glare Indoor Wood Courts (`backend/app/cv/pitch_mask.py`):**
  - Added `_merge_wood_shadow_glare()` invoked only when `best_type == "wood"`: builds a permissive candidate mask for dark/red-brown shadowed wood (`H <= 32` or `H >= 165`, `S: 18–200`, `V: 30–245`) and glossy specular glare (`S <= 30`, `V: 110–250`), opens speckles, and merges **only** 8-connected components touching a gentle 2px dilation of the primary bright wood contour.
  - Unifies shadowed indoor penalty boxes (e.g., *Thái Sơn Bắc vs Sahako*) with the bright court half while keeping detached upper ad boards and bottom crowd benches excluded. Grass/blue/gray court paths and all 4 crowd-hull guards (`oversized_hull`, `low_solidity`, `low_hull_fill`, `upper_frame_hull`) remain unchanged.
- **`PAUSED` Badge Overlapping Long Replay Filenames (`frontend/src/components/live/LivePreviewViewport.tsx`):**
  - Replaced separate absolute overlay badges with a single `inset-x-3 top-3 flex items-center justify-between gap-2` header bar using `min-w-0 flex-1 max-w-fit truncate` (plus `title` tooltip) on the source filename and `shrink-0` on the `PAUSED` badge.
- **Always Auto-Verify Runtimes on `/runtimes` Entry (`frontend/src/lib/runtimes-context.tsx`, `frontend/src/app/runtimes/page.tsx`):**
  - Removed `hasCheckedRef` so navigating into `/runtimes` always triggers `checkRuntimes()` even when a previous `report` exists, skipping only while `checking`, `installingId !== null`, or `batchRunning` is active.
  - Anchored the entry effect to `[ensureChecked]` (with a ref for `t.runtimes.checkErrorTitle`) so locale switches do not cause redundant checks, while keeping previous report, active installs, and `runtime:progress` logs persistent across tab switches.
### Changed
- Added targeted unit/component tests (`backend/tests/unit/test_v312_features.py`, `frontend/src/components/__tests__/V312Features.test.tsx`) and expanded `RuntimesPage.test.tsx` (idle re-entry re-verify, in-flight check skip, single-item install skip).
- Bumped version to **`3.1.2`** across all 5 manifests, workspace lockfile entries, and `scripts/build_release.ps1` (`dist\release-v3.1.2\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [3.1.1] - 2026-12-31 (CreateJobModal Numeric Inputs, Audio Momentum Axis Alignment & Futsal Pitch Mask Tuning)
### Fixed
- **Jumping Numeric Inputs in `CreateJobModal.tsx`:** Replaced direct `Number(e.target.value)` updates on `Sample FPS (0.5–15)`, `Player Confidence (0.05–0.95)`, and `Ball Confidence (0.05–0.95)` with draft string states (`sampleFpsText`, `playerConfText`, `ballConfText`) using `type="text"` and `inputMode="decimal"`. Users can freely clear, backspace, and type intermediate decimals (`"0."` → `"0.3"`) with zero cursor jumps or premature `0` resets. Parsing, validation, and clamping run only on `onBlur` or form submit with localized inline EN/VI/JA errors (`sampleFpsInvalid`, `playerConfInvalid`, `ballConfInvalid`) and preserved `localStorage` persistence for valid values.
- **`AudioMomentumPanel.tsx` X-Axis Start Alignment:** Anchored the SVG momentum domain `[minT, maxT]` directly to the actual sample range instead of forcing `minT = 0`, removing the diagonal ramp from `0:00` when jobs use `[start_s, end_s]` (e.g., starting at `41:05`). Clamped X coordinates onto `[0, svgW]` for safe single-sample rendering and aligned axis start/end labels.
### Changed
- **Dynamic Pitch Mask Margin & Crowd-Hull Guard (`backend/app/cv/pitch_mask.py`):**
  - Expanded active court convex-hull margin (`DEFAULT_HULL_EXPAND_MARGIN: 0.015 → 0.04`) and symmetric vertical foot tolerance (`DEFAULT_PERSON_FOOT_MARGIN: 0.015 → 0.02`) so far-touchline futsal players are no longer clipped.
  - Reordered morphology (`MORPH_OPEN` before `MORPH_CLOSE`) and added 4 lightweight crowd-hull guards (`oversized_hull > 0.90`, `low_solidity < 0.55`, `low_hull_fill < 0.55`, `upper_frame_hull` centroid y `< 0.35`) falling back safely on stand/banner frames while tracking `crowd_guard_rejected_frames` alongside accurate `person_pitch_mask_rejected` and `ball_pitch_mask_rejected` counters.
- Added targeted unit/component test suites (`frontend/src/components/__tests__/V311Features.test.tsx`, `backend/tests/unit/test_v311_features.py`).
- Bumped version to **`3.1.1`** across all 5 manifests, lockfiles, and `scripts/build_release.ps1` (`dist\release-v3.1.1\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [3.1.0] - 2026-12-30 (Dynamic Pitch Mask, Futsal Shot Tuning, Report Recall Clarity, Live Job Timer, Audio Momentum & Optional Vietnamese ASR)
### Added
- **Dynamic Pitch Mask (`backend/app/cv/pitch_mask.py`, 0 VRAM):**
  - Per-frame OpenCV HSV surface extraction & convex-hull filter supporting grass green, indoor blue/cyan futsal (`H: 88–132`, `S >= 25`), wood/parquet, and neutral gray courts (with safe fallback when the mask is too small or invalid).
  - Wired as an opt-in complement to static 4-corner Pitch ROI across batch CV (`pipeline.py`, `ball_tracker.py`, `CreateJobModal.tsx`) and `/live` (`worker.py`, `analytics.py`, `LiveControlPanel.tsx`), tracking `ball_pitch_mask_rejected` and `person_pitch_mask_rejected` in measured telemetry.
- **Live Elapsed Timer & Total Run Duration (`/videos`, `/videos/job`, zero schema change):**
  - Added `JobDurationLabel.tsx` and duration formatters (`formatElapsedClock`, `formatHumanDuration`, `computeJobDurationSeconds`) displaying a ticking clock while `running` (e.g., `04:12`) and total run duration once `paused` / `succeeded` / `failed` (e.g., `12m 34s`, `3h 50m`).
  - Updated `mark_job_paused()` and `recover_stale_jobs()` in `repository.py` to freeze `finished_at` while paused (cleared again on `requeue_paused_job()` / `mark_job_running()`).
- **Audio Energy Momentum + `Time Sync` (`backend/app/audio/momentum.py`, 0 VRAM):**
  - Streaming CPU-only RMS envelope extractor via `ffmpeg` + pure NumPy (zero `scipy`, zero `torch`), detecting excitement peaks shifted backward by a configurable `0.5–2.0s` `Time Sync` offset and returning bounded `estimated` timelines (or graceful `unavailable` when no audio track / `ffmpeg` is absent).
  - Exposed via `POST /api/v1/audio/momentum`, batch CV provenance (`audio_momentum`), and `AudioMomentumPanel.tsx` with interactive SVG timeline and offset slider.
- **Optional Vietnamese `faster-whisper` (`[audio]` extra, CPU INT8):**
  - Added `audio = ["faster-whisper>=1.1,<2"]` in `backend/pyproject.toml`, strictly CPU INT8 transcriber with Vietnamese futsal/phủi slang lexicon (`xỉa mũi`, `nã đại bác`, `găm góc`, `power-play`, `lỗi thứ 5`, etc.) in `backend/app/audio/transcriber.py`, and REST routes `GET /api/v1/audio/status` & `POST /api/v1/audio/transcribe` behind `audio_limiter`.
  - Added optional `RuntimeId::Audio` (`"audio"`) entry under **Optional** in `/runtimes` (`runtimes.rs`, `tauri.ts`, EN/VI/JA `i18n.ts`), reusing the safe pip maintenance-stop flow that preserves CUDA `torch`.
### Changed
- **Futsal `shot_segmentation.py` Tuning:** Closed the HSV cyan gap (`H: 90–95`), relaxed saturation floors for bright indoor lighting, added wood/gray indoor court detection, lowered `min_pitch_fraction` (`0.20 → 0.16`), and relaxed single-foreground-player box-height rejection for wide futsal shots (preventing the ~4% wide-pitch fallback seen on *Thái Sơn Bắc vs Sahako*).
- **Report Ball Recall Clarity (`reports.py`, `cv_analytics.py`):** Explicitly labeled both raw ball recall (`all frames`) and pitch-frame ball recall (`pitch frames`) denominators in deterministic key facts (`F1` vs `F2`/`F3`).
- Bumped version to **`3.1.0`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v3.1.0\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [3.0.0] - 2026-12-30 (Resumable CV Jobs, Shot Segmentation, Futsal Rules State, Win Probability Timeline & Futsal Profiles)
### Added
- **Pause / Resume & Crash-Safe Checkpoint Recovery (`SCHEMA_VERSION = 6`):**
  - Rebuilt `analysis_jobs` with `'paused'` status, `last_frame_idx`, and `checkpoint_json` (recreating `trg_jobs_ad_rag` and passing `PRAGMA foreign_key_check`).
  - Added cooperative `--watch-stdin` pause signaling (`SubprocessCVRunner`, `worker.py`, `JobPausedSignal`), duplicate-free frame resumption (`sampler.py`), per-class ByteTrack ID shifting, team-centroid checkpointing (`team.py`), and full-DB detection heatmap reconstruction (`pipeline.py`).
  - Added `POST /api/v1/jobs/{id}/pause`, `POST /api/v1/jobs/{id}/resume`, startup `recover_stale_jobs()` (marking interrupted `running` jobs with `frames_processed > 0` as `paused` instead of `failed`), and **Pause / Resume** UI buttons on `/videos` and `/videos/job` with amber `paused` status styling.
- **Smooth Sliding Indicators (`~200ms` pure CSS, `prefers-reduced-motion`):**
  - Added ResizeObserver-backed sliding indicators to `SystemSubTabs.tsx` (gold underline), `ChatScopeSidebar.tsx` (active mode background pill), and `LiveControlPanel.tsx` (2D-safe `translate3d` gold active pill for wrapped layouts).
- **Futsal Rules State & `Win Probability Timeline`:**
  - Extended `live_poisson.py`, `scoreboard_ocr.py`, `live/manager.py`, `api/live.py`, and `LiveScoreboardCard.tsx` with accumulated fouls (`0–5+`, warning at 5th foul / 10m penalty), `power-play` toggle, and red-card disadvantage producing bounded (`[0.50, 1.85]`), transparently disclosed `estimated` lambda adjustments.
  - Added bounded `probability_timeline` tracking with automatic event markers (`goal`, `foul_5`, `power_play`, `red_card`) rendered in a lightweight SVG `WinProbabilityTimeline.tsx` chart.
- **Shot Segmentation (Wide-Pitch Filter, `backend/app/cv/shot_segmentation.py`):**
  - Upgraded `cut_spike` detection into a reusable shot-segmentation filter combining strided HSV histogram diff, grass-green / futsal-blue pitch surface fraction, and player count / close-up box-height checks, with safe fallback for short or synthetic clips. Wired into batch CV (`pipeline.py`, `cv_analytics.py`), live CV (`live/worker.py`, `live/analytics.py`), `CVTacticalPanel.tsx`, and `LiveMetricsPanel.tsx`.
- **Futsal Player Profiles (`players` / `player_match_stats`):**
  - Extended `players` with `nickname` and `base_rating` (preserved across upstream sync upserts) and added `player_match_stats` for grassroots match logging without external APIs.
  - Added `POST/PATCH/DELETE /api/v1/football/players` (`manual_local` creation, `409` delete protection on upstream-synced rows) and `GET/POST/DELETE /api/v1/football/players/{id}/match-stats`, plus full EN/VI/JA UI on `/players` and `/players/detail` with `GK / Fixo / Ala / Pivot` quick pills.
### Changed
- Enabled `"PATCH"` in `CORSMiddleware.allow_methods` (`main.py`) for desktop `PATCH` calls while keeping CSRF guards intact.
- Bumped version to **`3.0.0`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v3.0.0\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [2.5.6] - 2026-12-29 (Replay Seek/Pause Controls, Pitch-Only Team Clustering Gate & UX Polish)
### Added
- **Replay Seek / Scrub & Pause Controls (`file_replay` ONLY):**
  - Added bounded JSON stdin IPC commands (`pause`, `resume`, `seek` via `cv2.CAP_PROP_POS_MSEC`) in `live/worker.py` (`ReplayControl`), `LiveSessionManager.control_replay()`, and CSRF-protected `POST /api/v1/live/replay/control` (returns `400` on non-replay sources, `409` when idle). Resets `BYTETracker`/ball/shots on seeks and resets `RollingTeamClassifier` centroids on jumps `>= 15s`.
  - Added optional **Start Time** offset in `LiveControlPanel.tsx` and a scrubbable timeline + Pause/Resume + `-1m` / `-10s` / `+10s` / `+1m` transport bar in `LivePreviewViewport.tsx` strictly when `source_type === "file_replay"`.
- **Sequential Job Numbers & Local Timestamps (`/videos`):** Prefixed every `CV Analysis Jobs` row with `#1`, `#2`, …, displayed local formatted completion/start date & time (`formatLocalDateTime`), and showed any configured `[start_s, end_s]` clip range.
- **Pitch-Only Team Clustering Gate (`team.py`, `pipeline.py`, `live/analytics.py`, `live/worker.py`):** Restricted KMeans jersey-color centroid fitting/refits to active wide-angle pitch-play frames (`players_in_frame >= 10`, strided HSV pitch-green fraction `>= 0.25`, non-cut-spike), preventing dark pre-match jackets/mascots/staff from skewing team shares and possession %.
- **Higher Sampled-Frame Cap & Batch `[start_s, end_s]` Range (`config.py`, `sampler.py`, `videos.py`, `CreateJobModal.tsx`):** Raised `cv_max_sampled_frames` default to `60,000` (max `200,000`) and `cv_job_timeout_s` to `7200.0`, and added optional Start/End time inputs with `Full` / `1st Half` / `2nd Half` presets.
### Fixed
- **Floating `SectionHelp` (`?`) Popover (`SectionHelp.tsx`):** Converted from inline block expansion to an `absolute z-40` floating overlay popover with viewport-edge placement, outside-click dismissal, and `Escape` dismissal (preserving enclosing modals).
- **Modal Drag-Select Dismissal (`CreateJobModal.tsx`, `LineupOcrModal.tsx`):** Tracked `mousedown` target on modal backdrops so closing occurs only when both `mousedown` and `click` hit the backdrop directly.
### Changed
- Bumped version to **`2.5.6`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v2.5.6\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [2.5.5] - 2026-12-29 (Full-Match Possession Fix, Kalman Ball Tracker, 2×2 Tiled Pass & Shell/Nav Polish)
### Fixed
- **Withheld `possession %` on real full-match videos (`possession.py`, `cv_analytics.py`, `live/analytics.py`, `reports.py`, UI):**
  - Added pitch-frame denominator filtering (`pitch_ball_detection_ratio` excluding `players_in_frame < 4` and cut-spike frames) while keeping raw `ball_detection_ratio` visible.
  - Added transparent `confidence_tier: "low_coverage"` estimated possession tier when `unknown_team_ratio <= 0.40` and `controlled_frames >= 50` (displaying exact `n=...` and amber caveat instead of hiding everything as `Withheld`). Strict `>= 15%` / `>= 25%` gates remain for `reliable` possession and passes.
- **`updateLiveScoreboard` double-stringify bug (`frontend/src/lib/api.ts`):** Passed raw object `payload` to `requestJson` instead of pre-stringifying.
### Added
- **Optional 2×2 Tiled Small-Object Ball Pass (`pipeline.py`, `api/videos.py`, `api/live.py`, `CreateJobModal`, `LiveControlPanel`):**
  - Re-scans frames where full-frame ball detection is absent or weak (`< 0.35`) in 4 overlapping quadrants with NMS deduplication; persisted in `localStorage` alongside `960px`/`1280px` broadcast guidance (EN/VI/JA).
- **2D Constant-Velocity Kalman Ball Tracker & Post-COCO Docs (`ball_tracker.py`, `models/README.md`):**
  - Upgraded from fixed alpha-beta to decoupled constant-velocity Kalman filtering with velocity decay, short-gap coasting (2–5 missed frames, `emit_predictions=False` by default to keep `measured` DB rows honest), and pitch-ROI outlier rejection.
  - Documented `YOLO11s/m/l`, Apache-2.0 `RT-DETR`, and `TrackNet/TrackNetV3` upgrade paths in `models/README.md`.
- **One-step Back Navigation (`BackButton.tsx`):** Detail pages (`/videos/job`, `/matches/detail`, `/teams/detail`, `/players/detail`) now call `router.back()` when history exists and fall back to their parent list route only when opened directly.
### Changed
- **Scrollbar below frameless header (`AppShell.tsx`):** Shell uses `h-screen overflow-hidden flex flex-col` with `min-h-0 flex-1 overflow-y-auto` on `<main>` so the scrollbar stays cleanly between the frameless header and bottom bar.
- **Smooth sliding active pill & `:focus-visible` rings (`AppShell.tsx`, `LanguageSwitcher.tsx`, `globals.css`):** Pure-CSS `transform`/`width` (`200ms`, zero extra deps, `prefers-reduced-motion` compliant) animated pills with green focus outlines restricted to `:focus-visible`.
- Bumped version to **`2.5.5`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v2.5.5\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [2.5.4] - 2026-12-28 (UX Polish, Frameless Header, OCR Unlock Fix, In-App API Keys & Mapped Team Names)
### Added
- **In-App Masked API Key Configuration (`backend/app/services/env_store.py`, `api/system.py`, `ApiKeysCard.tsx`):**
  - Save or clear `FAI_FOOTBALL_DATA_API_KEY` and optional custom `FAI_THESPORTSDB_API_KEY` safely into local `backend/.env` from `System → Health` or collapsible `Football Data → API Keys` drawer.
  - Strict ASCII charset allowlist, symlink/junction/BOM handling, atomic file replace, zero secret echo (including sanitized 422 `RequestValidationError` handler), no `os.environ` secret propagation to worker subprocesses, serialized `asyncio.Lock`, and live collector hot-reload with safe retirement of in-flight HTTP clients.
- **Allowlisted `open_runtime_folder` Command (`frontend/src-tauri/src/runtimes.rs`):**
  - Strictly maps `RuntimeId` enum variants to canonical non-reparse local directories with ancestor/containment checks and rate-limited direct `C:\Windows\explorer.exe` invocation (no shell).
- **Guided Pre-Analysis Match Setup, Searchable Picker & EN/VI/JA Auto-Suggest:**
  - Added `frontend/src/lib/match-matcher.ts` (diacritic-insensitive search + EN/VI/JA team alias matching tagged `estimated`, never auto-confirmed), `PreAnalysisMatchSetup.tsx` (source filter → searchable match picker → Home/Away cluster mapping + *Unlinked / Free clip* skip) in `/videos` and `/live`, and searchable match filter + suggestion chip in `MatchLinkPanel.tsx`.
- **Validated `localStorage` Parameter Persistence (`frontend/src/lib/preferences.ts`):**
  - Remembers last-used CV batch settings (`model`, `sample_fps`, `imgsz`, `player_conf`, `ball_conf`, `unload_ollama`, Pitch ROI & Homography preset; safe fallback when a saved model is removed) and Live Studio settings (`sample_fps`, `imgsz`, `window_s`, `model`, `overlay`, `unload_ollama`, scoreboard OCR / homography preset, ROI).
- **Human-Readable Collector Presets (`SourcesSyncPanel.tsx`, `thesportsdb.py`):**
  - Added labeled preset dropdowns & `<datalist>` suggestions across all 4 collector cards (`football-data.org`, `TheSportsDB` incl. `4429` World Cup & `4502` Euro, `OpenFootball`, and `StatsBomb` dual competition+season presets) while keeping custom values editable.
- **Per-Section Collapsible `?` Help Drawers (`SectionHelp.tsx`, EN / VI / JA):**
  - Added compact quick guides for `/videos`, `/live`, `Match Link`, `Pitch ROI`, `Homography`, `Scoreboard OCR`, `/football`, `/reports`, `/chat`, and `/runtimes`.
### Fixed
- **OCR Install `[WinError 5] Access is denied` on `cv2.pyd` (`backend.rs`, `runtimes.rs`):**
  - Added `BackendManager::stop_managed_for_maintenance()` to stop the managed backend (and Win32 Job child CV/live workers) before `pip-ocr`, pin existing `opencv-python` via CSPRNG-named exclusive-create temp constraints file (with fallback retry), and auto-restart the managed backend afterward.
### Changed
- **Unified Frameless Night-Stadium Header & Shorter Nav Labels (`lib.rs`, `capabilities/default.json`, `AppShell.tsx`, `i18n.ts`):**
  - Merged native window controls (`—`, `□`, `×`) into the draggable Night-Stadium header (`decorations: false`, minimal 5 `core:window:allow-*` permissions) and shortened EN/VI/JA nav pill labels for a compact dock.
- **Streamlined `/runtimes` Flat Hairline Layout:**
  - Replaced nested runtime boxes with clean hairline-divided rows in Night-Stadium colors (`Recommended for your GPU X/Y Verified` and `Optional`), compact `↓ Install` pill, and `···` menu containing only `Open folder`.
- **Real Mapped Team Names Everywhere (`live/*`, `CVTacticalPanel`, `HeatmapViewer`, `LiveMetricsPanel`, `LiveScoreboardCard`, `reports.py`):**
  - Whenever a CV job or `/live` session is linked with Home/Away mapping, UI labels, heatmaps, charts, live overlays (ASCII-safe), reports, and quality warnings display actual team names (falling back to `team_0` / `team_1` only when unlinked).
- Bumped version to **`2.5.4`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v2.5.4\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [2.5.2] - 2026-12-28 (Linked Media Library, Optional OCR Runtime, Scoreboard OCR + Live Poisson, Pre-Match Context, Homography + Live xG)
### Added
- **Linked Local Media Library (zero-copy, no 250 MB cap, `SCHEMA_VERSION = 5`):**
  - Desktop native Win32 `GetOpenFileNameW` file picker (`frontend/src-tauri/src/media_picker.rs`, zero new Tauri plugin capabilities) authenticated to FastAPI via a per-launch `BCryptGenRandom` `X-FAI-Desktop-Token` held only in Rust memory.
  - Strict local-path validation (blocks UNC, device prefixes, ADS, symlinks/reparse points, invalid magic bytes), instant head+tail+size `linked-quick:<sha256>` fingerprint, and `video_max_duration_s` raised to `14400.0` (4 h).
  - Non-destructive `DELETE /api/v1/videos/{id}` (never deletes user's linked file on disk), `PATCH /api/v1/videos/{id}/relink`, `Missing file` / `Relink` / `Remove` UI on `/videos`, and graceful linked/missing file handling in `/live`'s replay source picker.
- **Optional `[ocr]` Runtime Entry in `/runtimes`:**
  - Added `RuntimeId::Ocr` (`rapidocr>=3.0` + CPU `onnxruntime`) under **Optional** in `runtimes.rs`, `tauri.ts`, and EN/VI/JA `i18n.ts` with `--upgrade-strategy only-if-needed` install that preserves CUDA `torch`.
- **Scoreboard & Match Clock OCR → Live Dixon-Coles Poisson Updater (CPU-only):**
  - Bounded raw scoreboard crop IPC (`PACKET_SCOREBOARD_CROP = b"S"`, `<= 64 KiB`), thread-locked CPU RapidOCR parser + debounced anti-corruption `ScoreboardTracker` (`backend/app/live/scoreboard_ocr.py`).
  - Pure-Python `compute_live_poisson` (`backend/app/intelligence/live_poisson.py`) outputting exact `100.0%` W/D/L, Next Goal %, and Top 3 final scorelines (90-min football & 40-min futsal) with manual override (`PUT /api/v1/live/scoreboard`) and `LiveScoreboardCard.tsx`.
- **Richer Pre-Match Context (Strict No-Google-Scraping Policy):**
  - Added `match_context_snapshots` (`SCHEMA_VERSION = 5`), optional nullable lineup/injury extraction in `football_data_org.py`, `backend/app/intelligence/pre_match_context.py` (`GET /api/v1/intelligence/matches/{id}/context`), and `PreMatchContextCard.tsx` on `/matches/detail`.
- **4-Point Pitch Homography + Quality-Gated Live xG & 4-Class Weights Readiness:**
  - Added `backend/app/cv/homography.py` (6 presets incl. `futsal_40x20`, determinant/condition checks), `backend/app/cv/shots_xg.py` (strictly gated `estimated` Live xG/shots/dangerous attacks or `insufficient_data`), and `scripts/eval_cv_weights.py` (documented in `models/README.md`).
### Changed
- Bumped version to **`2.5.2`** across all 5 manifests + lockfiles + `scripts/build_release.ps1` (`dist\release-v2.5.2\FootballAI-win64x.zip` + `SHA256SUMS.txt`).

## [2.1.0] - 2026-12-28 (Self-Updater, Stable Release Asset, Ball/Official Hardening & Lineup OCR)
### Added
- **Stable Portable ZIP Filename & Release Asset Metadata (`scripts/build_release.ps1`, `update_checker.py`):**
  - Emits version-free `dist\release-v2.1.0\FootballAI-win64x.zip` (plus internal & outer `SHA256SUMS.txt` and `models/README.md`).
  - `POST /api/v1/system/updates/check` parses exact `FootballAI-win64x.zip` and `SHA256SUMS.txt` assets with strict HTTPS `github.com/mtv287/Football-AI/releases/download/<tag>/<asset>` validation (`can_auto_update`, `asset_url`, `asset_size_bytes`, `checksums_url`). Zero background phone-home.
- **Pure-Rust Staged Self-Updater (`frontend/src-tauri/src/updater.rs`, `VersionUpdateCard.tsx`):**
  - Zero-shell, zero-FS/HTTP-plugin Tauri v2 updater (`reqwest` rustls-tls, `sha2`, `zip`), adding manual **Update & Restart** button + live `update:progress` bar/stages inside the bottom-left version popover (EN/VI/JA) with GitHub Releases fallback on error.
  - Strictly enforces GitHub CDN redirect allowlist, fail-closed SHA-256 verification against both downloaded and internal `SHA256SUMS.txt`, Zip-Slip/symlink/size-bomb rejection, dev/git checkout refusal, detached `--apply-update` swapper with `.bak` rollback, and 100% preservation of `data/`, `uploads/`, `models/`, `backend/.env`, and `backend/.venv/`.
- **Ball Detection Stability, Official/Linesman Heuristic & 4-Class Model Import:**
  - Tightened `ball_tracker.py` (stricter box area/aspect gates, adaptive cold-start confidence + 2-frame confirmation, player head/torso overlap suppression, EMA box-size smoothing, velocity decay, tighter jump clamp).
  - Added fallback `backend/app/cv/officials.py` (batch & bounded online touchline/corner linesman + distinctive-kit referee outlier heuristic, active strictly in COCO mode) and `reclassify_tracks_as_referee()` in `repository.py`; officials are excluded from player counts/heatmaps and drawn in amber on live overlays.
  - Added `POST /api/v1/models/import` (explicit PyTorch pickle & AGPL-3.0 acknowledgement checkbox, streaming SHA-256 + `.meta.json` sidecar, 250 MB cap, symlink/overwrite guards), `models/README.md`, and the **Football 4-Class CV Models** panel on `/runtimes` (EN/VI/JA).
- **Optional CPU-Only Pre-Match Lineup OCR (`rapidocr>=3.0,<4` + `onnxruntime>=1.19`):**
  - Zero `torch`, zero GPU VRAM, thread-capped CPU ONNX (`backend/app/cv/lineup_ocr.py`, `backend/app/api/lineups.py`, `backend/app/storage/lineup_repo.py`).
  - Atomic SQLite **`SCHEMA_VERSION = 4`** migration adding `pre_match_lineups`.
  - Opt-in **Scan Lineup (OCR)** button & editable `LineupOcrModal.tsx` in `/videos` and `/live` (upload image, video frame, or active live frame; editable team name, formation, coach, players, GK flag; `estimated` provenance badge; EN/VI/JA).
### Changed
- Bumped version to **`2.1.0`** across all 5 manifests (`backend/app/__init__.py`, `backend/pyproject.toml`, `frontend/package.json` + `package-lock.json`, `frontend/src-tauri/Cargo.toml` + `Cargo.lock`, `frontend/src-tauri/tauri.conf.json`) and `scripts/build_release.ps1`.

## [2.0.0] - 2026-12-27 (Tactical Events, Probabilities, Fine-Tuned CV, Fast Screen Capture & Desktop Polish)
### Added
- **Desktop UI & UX Polish (Milestone 1):**
  - Shell-level `RuntimesProvider` (`frontend/src/lib/runtimes-context.tsx`) keeps `/runtimes` verification report, active install state, and live `runtime:progress` logs persistent across tab navigation without re-running `check_runtimes()`.
  - Clickable bottom-left sidebar version card & popover (`VersionUpdateCard.tsx` + shared `useUpdateCheck` hook, EN/VI/JA): shows `Installed v2.0.0`, manual **`Check for updates`** (`POST /api/v1/system/updates/check`), **`Other versions`** link (`https://github.com/mtv287/Football-AI/releases`), and inline status/error feedback.
  - Genericized `/live` `screenHint` copy across EN/VI/JA (no third-party brand mentions).
- **Phase A — StatsBomb Events & Deterministic Outcome Probabilities (Milestone 2):**
  - Consolidated atomic SQLite **`SCHEMA_VERSION = 3`** migration (`backend/app/storage/db.py`): adds `match_team_stats` and `match_events` tables and expands `tracks`/`detections.object_class` `CHECK` constraints to `('player', 'goalkeeper', 'referee', 'ball')` with pre-transaction `PRAGMA foreign_keys = OFF` and `PRAGMA foreign_key_check`.
  - **StatsBomb Open Data events** parser & bounded collector (`statsbomb_events.py`, `statsbomb.py`, `GET /api/v1/football/matches/{match_id}/events`) with full provenance and Hudl/StatsBomb attribution.
  - Deterministic **Dixon-Coles Poisson + Elo** engine (`probabilities.py`, `GET /api/v1/intelligence/matches/{match_id}/probabilities`, `GET /api/v1/intelligence/teams/predict`): chronologically leakage-safe, exact `100.0%` rounding, `insufficient_data` gating.
  - Tactical Press Room Match Center UI (`MatchProbabilitiesCard.tsx`, `MatchEventsPanel.tsx` with SVG 120×80 shot map and filterable timeline, EN/VI/JA) plus report & RAG integration.
- **Phase B — CV & Live Capture Upgrades (Milestone 3):**
  - **4-corner Pitch ROI polygon** filtering (`backend/app/cv/roi.py`, `PitchRoiEditor.tsx`, `GET /api/v1/videos/{id}/thumbnail`) in both `/videos` and `/live`.
  - Safe local **football/futsal fine-tuned YOLO** support (`models_catalog.py`, `GET /api/v1/videos/models`, dynamic COCO vs. 4-class `player`/`goalkeeper`/`referee`/`ball` per-class ByteTrack with disjoint track IDs, GK/referee excluded from outfield KMeans `k=2`, zero remote auto-download).
  - **Ball temporal smoothing & outlier jump filter** (`ball_tracker.py`: size/aspect gate, timestamp-based alpha-beta smoother, 2-frame pass re-acquisition).
  - Strictly quality-gated `estimated` **possession %** and **pass counts** (`possession.py`, dynamically updating `unavailable_metrics` and `CVTacticalPanel` / `LiveMetricsPanel`).
  - **Live screen capture upgrade:** monotonic deadline pacing (`live/worker.py`), reusable-GDI-buffer `PrintWindow` (`27.6 FPS` @ 1080p), and optional MIT-licensed **`windows-capture`** WGC backend (`30.0 FPS`, `0.05 ms` read mean; `wgc` extra in `pyproject.toml`).
- **LLM Grounding Alignment (Milestone 4):**
  - `grounding.py` allows StatsBomb `measured` event metrics and `computed` Poisson/Elo percentages on non-CV match queries, keeps physical CV claims (`km run`, `m/s`, `xG`) strictly blocked, and allows CV possession/passes only when quality gating passed (`estimated`).
### Changed
- Bumped version to **`2.0.0`** across all 5 manifests (`backend/app/__init__.py`, `backend/pyproject.toml`, `frontend/package.json` + `package-lock.json`, `frontend/src-tauri/Cargo.toml` + `Cargo.lock`, `frontend/src-tauri/tauri.conf.json`) and `scripts/build_release.ps1`.

## [1.0.2] - 2026-12-26 (Runtimes Error Clarity, CUDA Install Order & Sidebar Version)
### Fixed
- **Surface real Tauri string errors on `/runtimes` (`frontend/src/app/runtimes/page.tsx`):** Added private `formatTauriError(err, fallback)` helper so string rejections from Tauri `invoke()` (plus `Error.message` and message-bearing objects) appear in the error banner instead of duplicating `"Installation error"`.
- **CUDA-first `.venv` setup, CPU-to-CUDA replacement & stderr tail capture (`frontend/src-tauri/src/runtimes.rs`):**
  - On NVIDIA hosts, `install_backend_venv` now installs CUDA `torch` + `torchvision` **before** running `pip install -e ".[cv]"` so `ultralytics` never downloads `torch+cpu` first.
  - `install_pytorch` detects existing `+cpu` / non-CUDA installs (or leftover `torch` site-packages) and passes `--force-reinstall` (preserving CUDA wheel dependencies) to replace them, then verifies `torch.cuda.is_available() == True`.
  - Streaming installer commands now capture the last non-empty stderr line and include it in the returned error string; stripped Windows verbatim `\\?\` prefixes before passing paths to Python/pip; raised torch probe timeout from `20s` to `30s`.
  - Fixed `install_yolo_model` Python script indentation (Rust backslash line continuations previously stripped leading spaces inside `try`/`except`/`if`, causing `IndentationError` during clean-folder `yolo11n.pt` download).
### Added
- **Sidebar footer version label (`AppShell.tsx`):** Displays the muted current app version (`v1.0.2`) at the bottom-left of the sidebar, sourced from `frontend/package.json` via `next.config.ts` / `vitest.config.ts`.
### Changed
- Bumped version to **`1.0.2`** across `backend/app/__init__.py`, `backend/pyproject.toml`, `frontend/package.json` (+ `package-lock.json`), `frontend/src-tauri/Cargo.toml` (+ `Cargo.lock`), `frontend/src-tauri/tauri.conf.json`, and `scripts/build_release.ps1`.

## [1.0.1] - 2026-12-26 (Single-ZIP Portable Package & Built-In Runtimes Manager)
### Added
- **Single-ZIP Portable Package (`scripts/build_release.ps1`):**
  - Emits `dist\release-v1.0.1\FootballAI-v1.0.1-win-x64.zip` containing `FOOTBALL AI.exe`, clean `backend/` source (excluding `.venv`, `.env`, `__pycache__`, tests, and DBs), `scripts/`, empty `models/` & `data/` directories, `README.md`, and internal `SHA256SUMS.txt` (plus outer archive `SHA256SUMS.txt`). Optional `-IncludeNsis` flag preserves NSIS installer builds.
  - Added strict forbidden-directory/forbidden-file checks across staged portable contents before compression.
- **Built-In Rust/Tauri Runtimes Checker & One-Click Installer (`frontend/src-tauri/src/runtimes.rs`):**
  - Added strictly allowlisted Tauri commands (`check_runtimes`, `install_runtime`, `start_backend`, `start_ollama`) with zero `tauri-plugin-shell`, zero arbitrary shell execution, strict `RuntimeId` enum deserialization, Win32 Job Object supervision for in-flight installers, and single-flight locking.
  - Detects NVIDIA GPU (`nvidia-smi`), Python 3.13 (rejecting 3.15+), `backend\.venv`, PyTorch (accepting any CUDA-enabled install including `cu132` as `Verified` on NVIDIA hosts; driver-selected CUDA wheel index for fresh installs), `models/yolo11n.pt`, Ollama service (loopback TCP), `qwen3:1.7b`, and `ffprobe`.
  - Streams sanitized progress lines via `runtime:progress` events using least-privilege capabilities (`core:event:allow-listen`, `core:event:allow-unlisten` only).
- **Non-Blocking First-Run UX & Runtimes UI (`/runtimes`, EN / VI / JA):**
  - Removed the blocking Win32 `MessageBoxW` startup error dialog when runtimes are missing; the desktop shell now opens `/runtimes/` cleanly, verifies/installs missing runtimes, auto-starts the backend, and transitions into `/` without restarting.
  - Added Tactical Press Room `/runtimes` page with grouped **Recommended for your GPU (`X/Y Verified`)** + **Optional**, **Verify all runtimes**, **Setup Missing**, per-row status badges (`Verified`, `Running`, `Missing`, `Installing`, `Error`), expandable Live Install Log drawer, and clean web-mode fallback.
### Changed
- Bumped version to **`1.0.1`** across `backend/app/__init__.py`, `backend/pyproject.toml`, `frontend/package.json` (+ `package-lock.json`), `frontend/src-tauri/Cargo.toml` (+ `Cargo.lock`), and `frontend/src-tauri/tauri.conf.json`.
- Separated portable `backend/` source directory discovery from `.venv` validation in `frontend/src-tauri/src/backend.rs` and derived `app_root` cleanly next to the extracted executable.

## [1.0.0] - 2026-12-26 (Phase 7 — Optimization, Security Hardening, Packaging & Release)
### Added
- **Manual Opt-In GitHub Releases Update Check (`backend/app/services/update_checker.py`, `/system`):**
  - Added CSRF-protected `POST /api/v1/system/updates/check` querying `api.github.com/repos/mtv287/Football-AI/releases/latest` strictly on button click (zero background calls, zero auto-download/install, `FAI_UPDATE_CHECK_ENABLED` opt-out).
  - Hardened with SemVer 2.0.0 prerelease ordering, dot-segment-proof HTTPS `github.com/{repo}/releases/tag/...` validation (backend & frontend `toSafeGitHubReleaseUrl`), `trust_env=False`, `follow_redirects=False`, `Content-Encoding` identity check, `256 KiB` cap, wall-clock timeout, bounded waiter queue, and no caching of transient errors.
  - Added EN/VI/JA **Software Updates** panel on `/system` with `AbortController` unmount cleanup and stale-state clearing on error.
- **Reproducible Windows NSIS Packaging (`scripts/build_release.ps1`):**
  - Validates all 5 release manifests (`1.0.0`), runs backend/frontend/Rust gates, cleans stale `frontend/out` & NSIS installers, safely stages `FOOTBALL AI_1.0.0_x64-setup.exe` (`2.28 MB`) and `football-ai-desktop.exe` (`8.77 MB`) inside `dist\release-v1.0.0\` with strict `-OutDir` containment and forbidden-file checks, and emits UTF-8 `SHA256SUMS.txt`.
- **University Demo Script & Profiling (`DEMO_SCRIPT.md`, `scripts/bench_phase7_profile.py`):**
  - Added repeatable 5-minute pre-demo checklist, 8–10 minute live presentation script, and honest limitations & AGPL-3.0 licensing summary.
  - Profiled SQLite WAL/FTS5 (`82.6 ms` delta rebuild, `26.7 ms` p50 RAG retrieve, `15.4 ms` p50 diagnostics, exact `5×200 / 3×429` FIFO backpressure, all 4 query plans indexed, `1.55 MB` `frontend/out/`).
### Changed
- Bumped version to **`1.0.0`** across `backend/app/__init__.py`, `backend/pyproject.toml`, `frontend/package.json` (+ `package-lock.json`), `frontend/src-tauri/Cargo.toml`, and `frontend/src-tauri/tauri.conf.json`.
- Clarified installed attach-mode guidance in `frontend/src-tauri/src/backend.rs` when `backend/.venv` is absent outside the repository.
- Upgraded `setuptools` (`78.1.0 → 84.2.1`) in `backend/.venv` without touching `torch 2.16.0+cu132`; documented non-applicable/build-only audit findings in `DECISIONS.md` (`D-023`).
- Preserved commits `74f5c60` (Discord-style `PrintWindow` screen/window capture, 1–30 FPS presets, Tactical Press Room UI) and `12b1649` (generic public `README.md`).
- Updated `.env.example` with Phase 7 `FAI_UPDATE_CHECK_*` / `FAI_GITHUB_REPO` defaults and aligned `FAI_LIVE_DEFAULT_SAMPLE_FPS=5.0`; added `dist/` to `.gitignore`.
### Verified
- Parallel `security-reviewer` & `code-reviewer` findings resolved; `310` backend unit tests (`80%` branch cov, `ruff` clean), `48/48` frontend Vitest (`92.6%` lines / `83.6%` funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8/8` Rust unit tests (`clippy`/`fmt` clean), secret/history scan clean, and live `football-ai-desktop.exe` auto-start (`v1.0.0`, CSRF `403`, live GitHub `no_releases`, `0` orphans) + attach-mode smoke tests passed.

## [0.6.0] - 2026-12-26 (Phase 6 — Live Stream Ingestion & Real-Time Sampled Analysis)
### Added
- **Isolated Live CV Pipeline & Framed IPC (`backend/app/live/`, `backend/app/services/stdio.py`, `D-022`):**
  - Added isolated worker subprocess (`python -m app.live.worker`, zero `torch` in FastAPI) driven by `stdin` JSON startup config (keeping stream credentials out of OS argv) + non-blocking Windows `PeekNamedPipe` `"stop\n"`/EOF shutdown (`app/services/stdio.py`), with `fd 1` duplicated to a private binary-framed IPC stream (`ipc.py`) and a 1-slot `LatestFrameMailbox` drop buffer keeping RAM flat over long runs.
  - Added `sources.py` supporting real-time paced looping `file_replay` (built-in `data/football1.mp4` or uploaded UUID, zero arbitrary host paths), local `webcam` (`0..8`, Windows `CAP_DSHOW`), and strictly opt-in `stream_url` (`FAI_LIVE_ALLOW_STREAM_URL=false` default) with scheme/parser-differential/optional-host-allowlist/DNS+IP SSRF checks, `#EXTM3U` HLS sniffing & 64 KiB cap, redirect blocking, credential scrubbing, and 4K resolution bounds.
  - Added bounded online `RollingTeamClassifier` (LRU 120 tracks, centroid-anchored CIELAB KMeans) and `RollingLiveAnalytics` (`measured`/`estimated`, `image_normalized`, `ball_detection_ratio >= 0.15` & `>= 3` gating, rolling `32×18` density grids, unavailable-metric disclosures), plus `YoloByteTrackAnalyzer.reset_tracker()` for clean replay loop wraps.
  - Added in-memory `LiveSessionManager` (`manager.py`) behind `gpu_limiter` (max 1 active live session, serialized stop, fail-fast `409`/`429`, optional Ollama unload) and `/api/v1/live/*` endpoints (`api/live.py`: `/sources`, `/status`, rate-limited `/start`, idempotent `/stop`, origin-checked SSE `/events` with `110 s` proxy-safe recycle & cooperative `desktop_runner.py` shutdown wakeup, `/frame` JPEG, `/heatmaps/{scope}`), plus `live` diagnostics summary in `/api/v1/system/diagnostics`.
- **Live Studio UI & EN/VI/JA i18n (`frontend/`):**
  - Added statically exportable `/live` route (`app/live/page.tsx`), `use-live-session.ts` (visibility-aware SSE with immediate `EventSource.CLOSED`/error polling fallback, non-self-aborting frame/heatmap fetches, and post-commit Blob URL revocation), `fetchLiveFrameBlobUrl` (strict `image/jpeg` + SOI magic-byte & 512 KiB validation preserving `CORP: same-origin`), `LiveControlPanel`, `LivePreviewViewport`, and `LiveMetricsPanel`.
  - Linked `/live` from `AppShell`, added live indicator badge to `TelemetryStrip`, updated `StatusBadge`, and added complete EN/VI/JA localization.
- **Verification:**
  - Parallel `python-reviewer`, `typescript-reviewer`, and `security-reviewer` audits resolved; `268` backend unit tests (81% branch cov, `ruff` clean) + live RTX 3050 GPU `test_live_stream.py` (`12.04 s`), `45/45` frontend Vitest tests (93.1% lines / 85.0% funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8/8` Rust tests (`clippy`/`fmt` clean), and live `football-ai-desktop.exe` 30 s loop-wrap + `1.39 s` mid-stream `WM_CLOSE` zero-orphan verification passed.

## [0.5.0] - 2026-12-25 (Phase 5b — Tauri v2 Desktop Shell)
### Added
- **Tauri v2 Windows Desktop Shell (`frontend/src-tauri/`, `D-021`):**
  - Installed `@tauri-apps/cli` `2.13.1` and built the native Windows desktop shell (`football-ai-desktop.exe`, ~9.17 MB) embedding the statically exported Next.js Liquid Glass + EN/VI/JA studio.
  - Zero-privilege capability model (`capabilities/default.json` with `permissions: []`, `withGlobalTauri: false`, `assetProtocol.enable: false`, no FS/shell/HTTP plugins), hardened desktop CSP (`connect-src 'self' http://127.0.0.1:8000`) + desktop security headers, strict `on_navigation` app-origin allowlist (denying external redirects without auto-opening), and rate-limited public-`https://` OS browser opening via `ShellExecuteW` in `on_new_window`.
  - Managed local FastAPI supervisor (`src/backend.rs`, `src/win_job.rs`): probes `127.0.0.1:8000/health` (verifying `CORP: same-origin` + schema) to attach cleanly without taking ownership when already running, rejects foreign listeners on port `8000`, or spawns `backend/.venv/Scripts/python.exe -E -s -m app.desktop_runner` under `CREATE_NO_WINDOW` (exe-anchored discovery, never global Python 3.15) bound to a Win32 Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) for guaranteed zero-orphan Python/CUDA cleanup. Ollama remains external (`127.0.0.1:11434`).
- **Managed Desktop Backend Entrypoint & Transport (`backend/app/desktop_runner.py`, `backend/app/config.py`):**
  - Added headless `desktop_runner.py` with non-blocking Windows `PeekNamedPipe` stdin-EOF graceful shutdown (`timeout_graceful_shutdown=3.0`, `use_colors=False`, `proxy_headers=False`, loopback + `allowed_hosts` validation).
  - Added `http://tauri.localhost` and `tauri://localhost` to default `Settings.cors_origins` while keeping `CORP: same-origin`, `TrustedHostMiddleware`, and external-origin `403` CSRF protection untouched.
- **Static Export Routing & Dual-Mode Frontend Build (`frontend/`):**
  - Migrated `jobs/[jobId]`, `matches/[matchId]`, `teams/[teamId]`, and `players/[playerId]` to `<Suspense>`-wrapped static query-param routes (`/videos/job?id=`, `/matches/detail?id=`, `/teams/detail?id=`, `/players/detail?id=`) via `src/lib/routes.ts` with clean `key`-remounted state isolation and dot-segment/length guards.
  - Updated `next.config.ts` and added `scripts/build-desktop.mjs` (`npm run build:desktop`) for conditional `output: "export"` + `trailingSlash: true` while preserving web dev/server rewrites, headers, and loopback-guarded legacy redirects; updated `src/lib/api.ts` for strict `NEXT_PUBLIC_API_BASE_URL` validation and non-JSON 2xx `ApiError(502)` checks.
- **Verification:**
  - Parallel `security-reviewer`, `python-reviewer`, `typescript-reviewer`, and `code-reviewer` audits resolved; `225` backend unit tests (86% coverage, `ruff` clean), `41` frontend Vitest tests (93.8% lines / 84.0% funcs, `tsc`/`eslint`/`next build`/`build:desktop` clean), `8` Rust unit tests (`cargo clippy --all-targets -- -D warnings`, `cargo fmt --check`), and live `football-ai-desktop.exe` auto-start + attach-mode smoke verification passed.

## [0.5.0-alpha] - 2026-12-24 (Phase 5a — Next.js Tactical Analytics Web Studio)
### Added
- **Portable Node.js 22 LTS Toolchain (`D-019`):** Installed official SHA-256 verified `node-v22.24.0-win-x64.zip` (`npm 10.9.9`) into `%LOCALAPPDATA%\Programs\nodejs`, added to User PATH, and disabled Next.js telemetry.
- **Next.js 15 App Router Web Studio (`frontend/`, `D-020`):**
  - Dark-first pitch-emerald / slate tactical analytics aesthetic with strict provenance badges (`measured`, `computed`, `estimated`, `llm_generated`, `abstained`), zero external font/telemetry calls, and 100% untouched Phase 1–4 FastAPI backend.
  - Hardened loopback rewrite proxy (`next.config.ts`) forwarding `/health` and `/api/v1/:path*` to `FAI_BACKEND_ORIGIN` with Host-header DNS-rebinding guard (`404` on non-loopback `Host`), `proxyTimeout: 130_000`, `middlewareClientMaxBodySize: "260mb"`, and CSP/CORP/COOP/XFO headers.
  - Typed API client (`src/lib/api.ts`) with XHR upload progress + cancel/timeout, sanitized `ApiError`, strict `image/png` + PNG magic-byte Blob URL heatmap loader (preserving backend `CORP: same-origin`), allowlisted HTTPS badge/link normalizers, and visibility-aware polling.
  - 11 App Router routes: Command Center (`/`), Video & CV Lab (`/videos`, `/videos/jobs/[jobId]`), Football Data Hub (`/football`), Match Center (`/matches/[matchId]`), Team Analytics + H2H (`/teams/[teamId]`), Player Directory & NULL-safe Scoped Stats (`/players`, `/players/[playerId]`), Two-Layer Reports & Hybrid Knowledge Search (`/reports`), Grounded RAG & General Qwen3 Chat Studio (`/chat`), and System Telemetry (`/system`), plus `error.tsx` and `not-found.tsx`.
- **Tests & Live Verification (`frontend/src/**/__tests__`):**
  - 33 Vitest + React Testing Library tests (91.9% line coverage, 82.9% function coverage), `tsc --noEmit`, `eslint .` (0 errors/0 warnings), production `next build`, parallel `typescript-reviewer` & `security-reviewer` audits, live 10-step proxy/upload/GPU-CV/sync E2E verification, and 5-route live browser UI audit (0 console errors).

## [0.4.0] - 2026-12-24 (Phase 4 — Football Intelligence Engine)
### Added
- **SQLite WAL + External-Content FTS5 + Local Vector Storage (`backend/app/storage/`):**
  - Atomic `BEGIN IMMEDIATE` `PRAGMA user_version` schema migrations (`SCHEMA_VERSION=2`) in `db.py` with `video_match_links`, `match_reports` (cross-column JSON/report-type/narrative CHECK invariants), `rag_docs` (including `away_team_id`), trigger-maintained external-content `rag_docs_fts`, parent-delete orphan cleanup triggers, `rag_embeddings` (BLOB-length & norm CHECK constraints), and composite indexes.
  - PG-portable `IntelligenceRepository` & `KnowledgeIndex` Protocols (`intelligence_models.py`, `intelligence_repo.py`) with two-phase float64 cosine vector search, similarity floors, strict `allow_nan=False` JSON writes, chunked WAL transactions, and `ANALYZE`/`PRAGMA optimize`.
- **Football Statistics & Honest CV Tactical Analytics (`backend/app/intelligence/`):**
  - `football_stats.py`: deterministic `computed` league standings (knockout-stage exclusion, truncation tracking, symmetric upstream diff), team form/streaks/home-away/HT-FT splits, same-source head-to-head, and scope-isolated NULL-safe player summaries with paired per-90 rates.
  - `cv_analytics.py`: chunk-streamed `measured` detection/fragmentation telemetry + `estimated` `image_normalized` spatial centroids/spread/separation, observed-frame cut spikes, aspect-adjusted ball proximity gated on `ball_detection_ratio >= 0.15`, and explicit unavailable-metric disclosures.
- **CPU-Only Embeddings, Hybrid RAG, Grounded Chat & Match Reports (`backend/app/intelligence/`):**
  - `embeddings.py`: `EmbeddingProvider` Protocol with Tier 0 pure-NumPy trigram hashing default (`trigram`), `none`, and Tier 1 optional CPU ONNX (`fastembed`, `[intel]` extra, thread-locked, offline-default, zero `torch`).
  - `rag_indexer.py` & `rag.py`: thread-safe delta `KnowledgeIndexer` (in-memory standings, unchanged-CV skip, batched embeddings, O(1) CV & report indexing, never indexes `llm_generated` prose), NFKC prompt-injection sanitizer, and two-stage SQL-first + FTS5/Vector RRF `HybridRetriever`.
  - `grounding.py` & `reports.py`: conservative `num_ctx` token budgeter, randomized `<evidence_...>` user-context isolation, NFKC pre-LLM abstention (missing evidence & forbidden CV metrics), post-LLM citation/CV claim validation, per-call `OllamaClient` `temperature` support, and two-layer persisted match/CV reports (deterministic JSON + opt-in narrative that never overwrites ready narratives on transient LLM failure).
- **REST API & Security Hardening (`backend/app/api/intelligence.py`, `chat.py`, `system.py`, `main.py`):**
  - Added `/api/v1/intelligence/*` endpoints (match links, computed standings, team analytics, H2H, player summary, CV tactical summary, RAG rebuild/search, grounded `/chat`, reports & narratives), backward-compatible `grounding=true` opt-in on `/api/v1/chat`, intelligence telemetry in `/api/v1/system/diagnostics`, ASGI streaming body-size middleware (closing `Transfer-Encoding: chunked` 413 bypass), loopback `api_host` guard, and `PUT`/`DELETE` CORS + allowlisted `Sec-Fetch-Site` CSRF defense.
- **Tests (`tests/unit/test_intelligence_*.py`, `tests/integration/test_intelligence_live.py`):**
  - Unit tests, 33-case golden RAG/abstention/prompt-injection evaluation suite, and live end-to-end integration test (OpenFootball + RTX 3050 GPU CV + Qwen3 1.7B).

## [0.3.0] - 2026-12-24 (Phase 3 — Football Data)
### Added
- **SQLite WAL Football Data Repository (`backend/app/storage/`):**
  - Extended `db.py` with normalized tables (`leagues`, `teams`, `league_teams`, `players`, `matches`, `standings`, `player_stats`, `data_sync_runs`), domain `CHECK` + `json_valid` constraints, aligned composite indexes, `PRAGMA query_only = ON` read snapshots, and WAL verification.
  - Added `football_models.py`, `football_writers.py`, and `football_repo.py` implementing `FootballDataRepository` Protocol + `SQLiteFootballDataRepository` (pre-deduplicated atomic sync-run + bundle commits, single-snapshot pagination, Unicode-folded search, `NULLS LAST` ordering, Phase 4 PostgreSQL-ready).
- **Hardened HTTP & Pluggable Collectors (`backend/app/football/`):**
  - `http.py`: `FootballHttpClient` (HTTPS port-443 host allowlist, `Accept-Encoding: identity`, 10 MB streaming cap, wall-clock timeout, sliding-window rate limiter, `429`/`503` backoff releasing connections before sleep, strict JSON parsing, secret redaction) and `logging_config.py` silencing of `httpx`/`httpcore`.
  - `normalize.py`: Unicode diacritic folding, canonical names, UTC ISO-8601 kickoff parsing, bounded integers, HTTPS CDN `badge_url` sanitizer, coaching-role filter.
  - `collectors/`: `FootballCollector` Protocol + keyless collectors for **OpenFootball** (CC0), **StatsBomb Open Data** (with attribution + bounded lineups), and **TheSportsDB Free Tier** (`key=123` + structural custom-key redaction), plus optional **football-data.org v4** reading `FAI_FOOTBALL_DATA_API_KEY` (`SecretStr`) from `backend/.env`.
  - `sync.py`: `FootballSyncManager` behind independent `football_sync` concurrency limiter, stale-run recovery, opt-in periodic auto-sync (`false` by default), and clean shutdown.
- **REST API (`backend/app/api/football.py`):**
  - `GET /api/v1/football/sources`, `POST /api/v1/football/sync` (`202`), `GET /api/v1/football/sync/runs[/{run_id}]`, `GET /api/v1/football/leagues[/{league_id}/standings]`, `GET /api/v1/football/teams[/{team_id}]`, `GET /api/v1/football/players[/{player_id}/stats]`, `GET /api/v1/football/matches[/{match_id}]`; added `queues.football_sync` to `/api/v1/system/diagnostics`.
- **Tests (`tests/unit/test_football_*.py`, `tests/integration/test_football_live.py`):**
  - 148 unit tests (86% branch coverage) + 3 live keyless source integration tests, `ruff` clean.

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
