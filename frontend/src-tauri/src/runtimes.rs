//! Built-in runtime checker and strictly allowlisted installer for FOOTBALL AI desktop.
//!
//! Security invariants:
//! - Zero `tauri-plugin-shell` and zero arbitrary shell execution (`cmd.exe` / `powershell.exe`
//!   are never invoked). Every subprocess uses `Command::new(resolved_exe)` with fixed arguments.
//! - `RuntimeId` is a strict Rust enum deserialized with `snake_case` allowlisting.
//! - Long-running installer subprocesses run inside a Win32 Job Object (`KILL_ON_JOB_CLOSE`) and
//!   are serialized by a single-flight lock so exiting the app leaves zero orphan installers.
//! - Python subprocesses always strip `PYTHONPATH` / `PYTHONHOME` / `PYTHONSTARTUP` /
//!   `PYTHONUSERBASE` and pass `-E -s` when invoking `backend/.venv`.
//! - Ollama (`127.0.0.1:11434`) is probed strictly over raw loopback TCP and started detached
//!   so it stays independent of the desktop backend lifecycle.

use std::env;
use std::fs;
use std::io::{ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter};

#[cfg(windows)]
use std::os::windows::fs::MetadataExt;
#[cfg(windows)]
use std::os::windows::io::AsHandle;
#[cfg(windows)]
use std::os::windows::process::CommandExt;

use crate::backend::{
    locate_backend_dir, probe_health, resolve_app_root, strip_windows_verbatim_prefix,
    venv_python_path, BackendManager, HealthProbeResult, DEFAULT_BACKEND_HOST,
    DEFAULT_BACKEND_PORT,
};
use crate::security::ExternalOpenLimiter;
#[cfg(windows)]
use crate::win_job::WinJobObject;

#[cfg(windows)]
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;

pub const RUNTIME_PROGRESS_EVENT: &str = "runtime:progress";
pub const OLLAMA_MODEL_NAME: &str = "qwen3:1.7b";
pub const YOLO_MODEL_FILENAME: &str = "yolo11n.pt";

const OLLAMA_HOST: &str = "127.0.0.1";
const OLLAMA_PORT: u16 = 11434;
const OLLAMA_VERSION_TIMEOUT: Duration = Duration::from_millis(600);
const OLLAMA_TAGS_TIMEOUT: Duration = Duration::from_millis(1500);
const OLLAMA_START_TIMEOUT: Duration = Duration::from_secs(8);
const OLLAMA_START_POLL: Duration = Duration::from_millis(250);
const MAX_HTTP_RESPONSE_BYTES: usize = 128 * 1024;
const MAX_CAPTURE_BYTES: u64 = 64 * 1024;

const PROBE_TIMEOUT_SHORT: Duration = Duration::from_secs(5);
const PROBE_TIMEOUT_VENV: Duration = Duration::from_secs(12);
const PROBE_TIMEOUT_TORCH: Duration = Duration::from_secs(30);
const MIN_YOLO_MODEL_BYTES: u64 = 1_000_000;
const MAX_PROGRESS_LINE_CHARS: usize = 400;

const TORCH_INDEX_CU132: &str = "https://download.pytorch.org/whl/cu132";
const TORCH_INDEX_CU128: &str = "https://download.pytorch.org/whl/cu128";
const TORCH_INDEX_CU126: &str = "https://download.pytorch.org/whl/cu126";
const TORCH_INDEX_CU124: &str = "https://download.pytorch.org/whl/cu124";

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
#[cfg(windows)]
const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeId {
    Python,
    BackendVenv,
    Pytorch,
    YoloModel,
    Ollama,
    QwenModel,
    Ffprobe,
    Ocr,
    Audio,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeGroup {
    Recommended,
    Optional,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RuntimeStatus {
    Verified,
    Running,
    Missing,
    Installing,
    Error,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct GpuHardwareInfo {
    pub available: bool,
    pub name: Option<String>,
    pub driver_version: Option<String>,
    pub vram_total_mb: Option<u64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeItemReport {
    pub id: RuntimeId,
    pub group: RuntimeGroup,
    pub status: RuntimeStatus,
    pub required: bool,
    pub version: Option<String>,
    pub detail: String,
    pub can_install: bool,
    pub can_start: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RuntimeCheckReport {
    pub gpu: GpuHardwareInfo,
    pub app_root: Option<String>,
    pub backend_dir_found: bool,
    pub recommended_verified: usize,
    pub recommended_total: usize,
    pub optional_verified: usize,
    pub optional_total: usize,
    pub all_required_ready: bool,
    pub items: Vec<RuntimeItemReport>,
}

#[derive(Debug, Clone, Serialize)]
pub struct RuntimeProgressEvent {
    pub id: RuntimeId,
    pub stage: String,
    pub line: String,
    pub stream: String,
    pub done: bool,
    pub ok: Option<bool>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
struct TorchProbeOutput {
    version: String,
    cuda_available: bool,
    cuda_version: Option<String>,
}

struct ActiveInstall {
    id: RuntimeId,
    #[cfg(windows)]
    job: Option<WinJobObject>,
}

struct RuntimeManagerState {
    active: Option<ActiveInstall>,
    shutting_down: bool,
}

pub struct RuntimeManager {
    state: Mutex<RuntimeManagerState>,
}

impl RuntimeManager {
    pub fn new() -> Self {
        Self {
            state: Mutex::new(RuntimeManagerState {
                active: None,
                shutting_down: false,
            }),
        }
    }

    pub fn try_begin_install(&self, id: RuntimeId) -> Result<(), String> {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if guard.shutting_down {
            return Err("Application is shutting down.".to_owned());
        }
        if let Some(current) = guard.active.as_ref() {
            return Err(format!(
                "Another runtime operation ({:?}) is already in progress.",
                current.id
            ));
        }
        guard.active = Some(ActiveInstall {
            id,
            #[cfg(windows)]
            job: None,
        });
        Ok(())
    }

    pub fn is_shutting_down(&self) -> bool {
        let guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        guard.shutting_down
    }

    #[cfg(windows)]
    fn attach_active_job(&self, job: WinJobObject) -> Result<(), WinJobObject> {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if guard.shutting_down {
            return Err(job);
        }
        if let Some(active) = guard.active.as_mut() {
            active.job = Some(job);
            Ok(())
        } else {
            Err(job)
        }
    }

    #[cfg(windows)]
    fn take_active_job(&self) -> Option<WinJobObject> {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        guard.active.as_mut().and_then(|active| active.job.take())
    }

    pub fn finish_install(&self) {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        #[cfg(windows)]
        if let Some(mut active) = guard.active.take() {
            active.job.take();
        }
        #[cfg(not(windows))]
        {
            guard.active = None;
        }
    }

    /// Terminates any in-flight installer subprocess tree on application exit. Idempotent.
    pub fn shutdown(&self) {
        let job_to_kill = {
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            guard.shutting_down = true;
            #[cfg(windows)]
            {
                guard.active.as_mut().and_then(|active| active.job.take())
            }
            #[cfg(not(windows))]
            {
                let _ = &mut guard;
                None::<()>
            }
        };

        #[cfg(windows)]
        if let Some(job) = job_to_kill {
            let _ = job.terminate(1);
            drop(job);
        }
        #[cfg(not(windows))]
        {
            let _ = job_to_kill;
        }
    }
}

impl Drop for RuntimeManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

struct InstallGuard<'a> {
    manager: &'a RuntimeManager,
}

impl Drop for InstallGuard<'_> {
    fn drop(&mut self) {
        self.manager.finish_install();
    }
}

/// Fast startup readiness check used before creating the main WebView window.
/// Returns `true` only when `models/yolo11n.pt` exists in the resolved app root.
pub fn is_yolo_model_present_for_startup(backend_dir: Option<&Path>) -> bool {
    let dir = match backend_dir {
        Some(d) => d.to_path_buf(),
        None => match locate_backend_dir() {
            Ok(d) => d,
            Err(_) => return false,
        },
    };
    let app_root = resolve_app_root(&dir);
    check_yolo_model_file(&app_root).is_ok()
}

/// Checks hardware and all supported runtimes without mutating the system.
pub fn check_runtimes() -> RuntimeCheckReport {
    let gpu = detect_nvidia_gpu();
    let backend_dir = locate_backend_dir().ok();
    let app_root = backend_dir.as_deref().map(resolve_app_root);

    let python_item = check_python_item();
    let backend_venv_item = check_backend_venv_item(backend_dir.as_deref());
    let pytorch_item = check_pytorch_item(backend_dir.as_deref(), &gpu);
    let yolo_item = check_yolo_model_item(app_root.as_deref());
    let ollama_item = check_ollama_item();
    let ollama_running = ollama_item.status == RuntimeStatus::Running;
    let qwen_item = check_qwen_model_item(ollama_running);
    let ffprobe_item = check_ffprobe_item();
    let ocr_item = check_ocr_item(backend_dir.as_deref());
    let audio_item = check_audio_item(backend_dir.as_deref());

    let items = vec![
        python_item,
        backend_venv_item,
        pytorch_item,
        yolo_item,
        ollama_item,
        qwen_item,
        ffprobe_item,
        ocr_item,
        audio_item,
    ];

    let recommended_total = items
        .iter()
        .filter(|i| i.group == RuntimeGroup::Recommended)
        .count();
    let recommended_verified = items
        .iter()
        .filter(|i| {
            i.group == RuntimeGroup::Recommended
                && matches!(i.status, RuntimeStatus::Verified | RuntimeStatus::Running)
        })
        .count();
    let optional_total = items
        .iter()
        .filter(|i| i.group == RuntimeGroup::Optional)
        .count();
    let optional_verified = items
        .iter()
        .filter(|i| {
            i.group == RuntimeGroup::Optional
                && matches!(i.status, RuntimeStatus::Verified | RuntimeStatus::Running)
        })
        .count();
    let all_required_ready = items
        .iter()
        .filter(|i| i.required)
        .all(|i| matches!(i.status, RuntimeStatus::Verified | RuntimeStatus::Running));

    RuntimeCheckReport {
        gpu,
        app_root: app_root.map(|p| p.display().to_string()),
        backend_dir_found: backend_dir.is_some(),
        recommended_verified,
        recommended_total,
        optional_verified,
        optional_total,
        all_required_ready,
        items,
    }
}

/// Runs a single allowlisted runtime installation and streams sanitized progress lines.
pub fn install_runtime(
    app: &AppHandle,
    manager: &RuntimeManager,
    backend_mgr: &BackendManager,
    id: RuntimeId,
) -> Result<RuntimeCheckReport, String> {
    manager.try_begin_install(id)?;
    let _guard = InstallGuard { manager };

    emit_progress(
        app,
        id,
        "starting",
        &format!("Starting installation for {}", runtime_label(id)),
        "system",
        false,
        None,
    );

    let result = match id {
        RuntimeId::Python => install_python(app, manager),
        RuntimeId::BackendVenv => install_backend_venv(app, manager),
        RuntimeId::Pytorch => install_pytorch(app, manager),
        RuntimeId::YoloModel => install_yolo_model(app, manager),
        RuntimeId::Ollama => install_ollama(app, manager),
        RuntimeId::QwenModel => install_qwen_model(app, manager),
        RuntimeId::Ffprobe => install_ffprobe(app, manager),
        RuntimeId::Ocr => install_ocr(app, manager, backend_mgr),
        RuntimeId::Audio => install_audio(app, manager, backend_mgr),
    };

    if manager.is_shutting_down() {
        return Err("Installation cancelled because the application is closing.".to_owned());
    }

    let report = check_runtimes();
    match result {
        Ok(()) => {
            let item_ok = report.items.iter().any(|item| {
                item.id == id
                    && matches!(
                        item.status,
                        RuntimeStatus::Verified | RuntimeStatus::Running
                    )
            });
            if item_ok {
                emit_progress(
                    app,
                    id,
                    "complete",
                    &format!("{} verified successfully.", runtime_label(id)),
                    "system",
                    true,
                    Some(true),
                );
                Ok(report)
            } else {
                let msg = report
                    .items
                    .iter()
                    .find(|i| i.id == id)
                    .map(|i| i.detail.clone())
                    .unwrap_or_else(|| "Post-install verification failed.".to_owned());
                emit_progress(
                    app,
                    id,
                    "error",
                    &format!(
                        "{} finished but failed verification: {msg}",
                        runtime_label(id)
                    ),
                    "stderr",
                    true,
                    Some(false),
                );
                Err(msg)
            }
        }
        Err(err) => {
            let clean = sanitize_log_line(&err);
            emit_progress(app, id, "error", &clean, "stderr", true, Some(false));
            Err(clean)
        }
    }
}

/// Starts the external Ollama service detached (outside any Job Object) and waits for loopback readiness.
pub fn start_ollama_service() -> Result<(), String> {
    if probe_ollama_version(OLLAMA_VERSION_TIMEOUT).is_some() {
        return Ok(());
    }

    let ollama_exe = resolve_ollama_executable().ok_or_else(|| {
        "Ollama executable was not found. Install Ollama from the Runtimes screen first.".to_owned()
    })?;

    let mut cmd = Command::new(&ollama_exe);
    cmd.arg("serve")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP);

    let _child = cmd
        .spawn()
        .map_err(|e| format!("Failed to start Ollama service: {e}"))?;

    let deadline = Instant::now() + OLLAMA_START_TIMEOUT;
    while Instant::now() < deadline {
        if probe_ollama_version(OLLAMA_VERSION_TIMEOUT).is_some() {
            return Ok(());
        }
        thread::sleep(OLLAMA_START_POLL);
    }

    Err(
        "Ollama service started but did not respond on http://127.0.0.1:11434 within 8 seconds."
            .to_owned(),
    )
}

fn runtime_label(id: RuntimeId) -> &'static str {
    match id {
        RuntimeId::Python => "Python 3.13",
        RuntimeId::BackendVenv => "Backend Environment (.venv)",
        RuntimeId::Pytorch => "PyTorch",
        RuntimeId::YoloModel => "YOLO11n Weights",
        RuntimeId::Ollama => "Ollama Service",
        RuntimeId::QwenModel => "Qwen3 1.7B Model",
        RuntimeId::Ffprobe => "FFprobe / FFmpeg",
        RuntimeId::Ocr => "OCR (Lineup & Scoreboard)",
        RuntimeId::Audio => "Audio ASR (Vietnamese Commentary)",
    }
}

fn emit_progress(
    app: &AppHandle,
    id: RuntimeId,
    stage: &str,
    line: &str,
    stream: &str,
    done: bool,
    ok: Option<bool>,
) {
    let payload = RuntimeProgressEvent {
        id,
        stage: stage.to_owned(),
        line: sanitize_log_line(line),
        stream: stream.to_owned(),
        done,
        ok,
    };
    let _ = app.emit(RUNTIME_PROGRESS_EVENT, payload);
}

/// Strips ANSI CSI/OSC escape sequences and control characters, capping output length.
pub fn sanitize_log_line(raw: &str) -> String {
    let mut out = String::with_capacity(raw.len().min(MAX_PROGRESS_LINE_CHARS));
    let mut chars = raw.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '\x1b' {
            match chars.peek().copied() {
                Some('[') => {
                    chars.next();
                    for next in chars.by_ref() {
                        if ('@'..='~').contains(&next) {
                            break;
                        }
                    }
                    continue;
                }
                Some(']') => {
                    chars.next();
                    while let Some(next) = chars.next() {
                        if next == '\x07' {
                            break;
                        }
                        if next == '\x1b' && chars.peek() == Some(&'\\') {
                            chars.next();
                            break;
                        }
                    }
                    continue;
                }
                _ => continue,
            }
        }
        if c.is_control()
            || matches!(
                c,
                '\u{202A}'..='\u{202E}'
                    | '\u{2066}'..='\u{2069}'
                    | '\u{200E}'..='\u{200F}'
                    | '\u{061C}'
            )
        {
            if c == '\t' {
                out.push(' ');
            }
            continue;
        }
        out.push(c);
        if out.chars().count() >= MAX_PROGRESS_LINE_CHARS {
            break;
        }
    }
    out.trim().to_owned()
}

fn clear_python_env(cmd: &mut Command) {
    cmd.env_remove("PYTHONPATH")
        .env_remove("PYTHONHOME")
        .env_remove("PYTHONSTARTUP")
        .env_remove("PYTHONUSERBASE");
}

fn clear_pip_env(cmd: &mut Command) {
    cmd.env_remove("PIP_CONFIG_FILE")
        .env_remove("PIP_INDEX_URL")
        .env_remove("PIP_EXTRA_INDEX_URL")
        .env_remove("PIP_TRUSTED_HOST")
        .env_remove("PIP_FIND_LINKS")
        .env_remove("PIP_PRE")
        .env_remove("PIP_TARGET")
        .env_remove("PIP_PREFIX")
        .env_remove("PIP_USER");
}

fn run_command_capture(
    mut cmd: Command,
    timeout: Duration,
) -> Result<(bool, String, String), String> {
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd.spawn().map_err(|e| format!("spawn failed: {e}"))?;
    let stdout_handle = child.stdout.take().map(|pipe| {
        thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = pipe.take(MAX_CAPTURE_BYTES).read_to_end(&mut buf);
            String::from_utf8_lossy(&buf).into_owned()
        })
    });
    let stderr_handle = child.stderr.take().map(|pipe| {
        thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = pipe.take(MAX_CAPTURE_BYTES).read_to_end(&mut buf);
            String::from_utf8_lossy(&buf).into_owned()
        })
    });

    let deadline = Instant::now() + timeout;
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break st,
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(format!("timed out after {}s", timeout.as_secs()));
                }
                thread::sleep(Duration::from_millis(40));
            }
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!("wait failed: {e}"));
            }
        }
    };

    let stdout = stdout_handle
        .and_then(|h| h.join().ok())
        .unwrap_or_default();
    let stderr = stderr_handle
        .and_then(|h| h.join().ok())
        .unwrap_or_default();
    Ok((status.success(), stdout, stderr))
}

fn stream_reader_lines<R: Read>(
    reader: R,
    app: AppHandle,
    id: RuntimeId,
    stage: String,
    stream_name: &'static str,
) -> Option<String> {
    let mut reader = reader;
    let mut buf = [0u8; 1024];
    let mut pending = Vec::<u8>::with_capacity(256);
    let mut last_line: Option<String> = None;

    loop {
        match reader.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                for &b in &buf[..n] {
                    if b == b'\n' || b == b'\r' {
                        if !pending.is_empty() {
                            let raw = String::from_utf8_lossy(&pending);
                            let cleaned = sanitize_log_line(&raw);
                            if !cleaned.is_empty() {
                                emit_progress(&app, id, &stage, &cleaned, stream_name, false, None);
                                last_line = Some(cleaned);
                            }
                            pending.clear();
                        }
                    } else if pending.len() < 1024 {
                        pending.push(b);
                    }
                }
            }
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(_) => break,
        }
    }

    if !pending.is_empty() {
        let raw = String::from_utf8_lossy(&pending);
        let cleaned = sanitize_log_line(&raw);
        if !cleaned.is_empty() {
            emit_progress(&app, id, &stage, &cleaned, stream_name, false, None);
            last_line = Some(cleaned);
        }
    }

    last_line
}

pub fn format_command_failure(stage: &str, exit_status: &str, last_stderr: Option<&str>) -> String {
    if let Some(detail) = last_stderr.map(str::trim).filter(|s| !s.is_empty()) {
        format!("Step '{stage}' exited with status {exit_status}: {detail}")
    } else {
        format!(
            "Step '{stage}' exited with status {exit_status}. Review the install log for details."
        )
    }
}

fn run_streaming_command(
    app: &AppHandle,
    manager: &RuntimeManager,
    id: RuntimeId,
    stage: &str,
    mut cmd: Command,
) -> Result<(), String> {
    if manager.is_shutting_down() {
        return Err("Installation cancelled because the application is closing.".to_owned());
    }

    #[cfg(windows)]
    let job = WinJobObject::new_kill_on_close()
        .map_err(|e| format!("Failed to create Windows Job Object for installer: {e}"))?;

    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child: Child = cmd
        .spawn()
        .map_err(|e| format!("Failed to launch installer command: {e}"))?;

    #[cfg(windows)]
    {
        if let Err(err) = job.assign_process(child.as_handle()) {
            let _ = child.kill();
            let _ = child.wait();
            return Err(format!(
                "Failed to assign installer process to Windows Job Object: {err}"
            ));
        }
        if let Err(job_back) = manager.attach_active_job(job) {
            let _ = job_back.terminate(1);
            let _ = child.kill();
            let _ = child.wait();
            return Err("Installation cancelled because the application is closing.".to_owned());
        }
    }

    let out_handle = child.stdout.take().map(|stdout| {
        let app_c = app.clone();
        let stage_c = stage.to_owned();
        thread::spawn(move || stream_reader_lines(stdout, app_c, id, stage_c, "stdout"))
    });
    let err_handle = child.stderr.take().map(|stderr| {
        let app_c = app.clone();
        let stage_c = stage.to_owned();
        thread::spawn(move || stream_reader_lines(stderr, app_c, id, stage_c, "stderr"))
    });

    let status = child
        .wait()
        .map_err(|e| format!("Failed waiting for installer command: {e}"));

    // Drop the Win32 Job Object BEFORE joining pipe reader threads so any lingering
    // grandchild holding stdout/stderr open is terminated instead of deadlocking join().
    #[cfg(windows)]
    if let Some(job) = manager.take_active_job() {
        let _ = job.terminate(1);
        drop(job);
    }

    if let Some(h) = out_handle {
        let _ = h.join();
    }
    let last_stderr = err_handle.and_then(|h| h.join().ok()).flatten();

    let exit_status = status?;
    if manager.is_shutting_down() {
        return Err("Installation cancelled because the application is closing.".to_owned());
    }
    if !exit_status.success() {
        return Err(format_command_failure(
            stage,
            &exit_status.to_string(),
            last_stderr.as_deref(),
        ));
    }
    Ok(())
}

// --- Hardware & Binary Discovery ---

fn detect_nvidia_gpu() -> GpuHardwareInfo {
    let exe = {
        #[cfg(windows)]
        let canonical = {
            let sys = PathBuf::from(r"C:\Windows\System32\nvidia-smi.exe");
            if sys.is_file() {
                Some(sys)
            } else {
                None
            }
        };
        #[cfg(not(windows))]
        let canonical: Option<PathBuf> = None;
        canonical.or_else(|| resolve_in_path("nvidia-smi"))
    };

    let Some(smi) = exe else {
        return GpuHardwareInfo {
            available: false,
            name: None,
            driver_version: None,
            vram_total_mb: None,
        };
    };

    let mut cmd = Command::new(smi);
    cmd.args([
        "--query-gpu=name,driver_version,memory.total",
        "--format=csv,noheader",
    ]);
    match run_command_capture(cmd, PROBE_TIMEOUT_SHORT) {
        Ok((true, stdout, _)) => parse_nvidia_smi_csv(&stdout),
        _ => GpuHardwareInfo {
            available: false,
            name: None,
            driver_version: None,
            vram_total_mb: None,
        },
    }
}

pub fn parse_nvidia_smi_csv(stdout: &str) -> GpuHardwareInfo {
    let Some(first_line) = stdout.lines().map(str::trim).find(|l| !l.is_empty()) else {
        return GpuHardwareInfo {
            available: false,
            name: None,
            driver_version: None,
            vram_total_mb: None,
        };
    };

    let parts: Vec<&str> = first_line.split(',').map(str::trim).collect();
    if parts.len() < 2 || parts[0].is_empty() {
        return GpuHardwareInfo {
            available: false,
            name: None,
            driver_version: None,
            vram_total_mb: None,
        };
    }

    let vram_total_mb = parts.get(2).and_then(|raw| {
        raw.split_whitespace()
            .next()
            .and_then(|num| num.parse::<u64>().ok())
    });

    GpuHardwareInfo {
        available: true,
        name: Some(sanitize_log_line(parts[0])),
        driver_version: Some(sanitize_log_line(parts[1])).filter(|s| !s.is_empty()),
        vram_total_mb,
    }
}

pub fn parse_driver_major(driver_version: Option<&str>) -> Option<u32> {
    let raw = driver_version?.trim();
    raw.split('.').next()?.parse::<u32>().ok()
}

/// Returns ordered, verified PyTorch CUDA wheel index URLs for the detected NVIDIA driver.
pub fn select_cuda_wheel_indices(driver_version: Option<&str>) -> &'static [&'static str] {
    match parse_driver_major(driver_version) {
        Some(major) if major >= 580 => &[TORCH_INDEX_CU132, TORCH_INDEX_CU128, TORCH_INDEX_CU126],
        Some(major) if major >= 570 => &[TORCH_INDEX_CU128, TORCH_INDEX_CU126],
        _ => &[TORCH_INDEX_CU124, TORCH_INDEX_CU126],
    }
}

fn resolve_in_path(name: &str) -> Option<PathBuf> {
    let path_var = env::var_os("PATH")?;
    #[cfg(windows)]
    let candidates = [format!("{name}.exe")];
    #[cfg(not(windows))]
    let candidates = [name.to_owned()];

    for dir in env::split_paths(&path_var) {
        if !dir.is_absolute() {
            continue;
        }
        for file in &candidates {
            let full = dir.join(file);
            if full.is_file() {
                return Some(full);
            }
        }
    }
    None
}

fn resolve_winget_executable() -> Option<PathBuf> {
    #[cfg(windows)]
    if let Some(local) = env::var_os("LOCALAPPDATA") {
        let p = PathBuf::from(local)
            .join("Microsoft")
            .join("WindowsApps")
            .join("winget.exe");
        if p.is_file() {
            return Some(p);
        }
    }
    resolve_in_path("winget")
}

fn resolve_ollama_executable() -> Option<PathBuf> {
    #[cfg(windows)]
    if let Some(local) = env::var_os("LOCALAPPDATA") {
        let p = PathBuf::from(local)
            .join("Programs")
            .join("Ollama")
            .join("ollama.exe");
        if p.is_file() {
            return Some(p);
        }
    }
    resolve_in_path("ollama")
}

fn resolve_ffprobe_executable() -> Option<PathBuf> {
    if let Some(p) = resolve_in_path("ffprobe") {
        return Some(p);
    }
    #[cfg(windows)]
    if let Some(local) = env::var_os("LOCALAPPDATA") {
        let pkg_root = PathBuf::from(local)
            .join("Microsoft")
            .join("WinGet")
            .join("Packages");
        if let Ok(entries) = fs::read_dir(pkg_root) {
            for entry in entries.flatten() {
                let Ok(meta) = entry.metadata() else {
                    continue;
                };
                if meta.file_type().is_symlink() {
                    continue;
                }
                let name = entry.file_name();
                if !name
                    .to_string_lossy()
                    .to_ascii_lowercase()
                    .contains("ffmpeg")
                {
                    continue;
                }
                if let Ok(sub_entries) = fs::read_dir(entry.path()) {
                    for sub in sub_entries.flatten() {
                        let Ok(sub_meta) = sub.metadata() else {
                            continue;
                        };
                        if sub_meta.file_type().is_symlink() {
                            continue;
                        }
                        let candidate = sub.path().join("bin").join("ffprobe.exe");
                        if candidate.is_file()
                            && fs::symlink_metadata(&candidate)
                                .map(|m| !m.file_type().is_symlink())
                                .unwrap_or(false)
                        {
                            return Some(candidate);
                        }
                    }
                }
            }
        }
    }
    None
}

/// Resolves a compatible Python 3.13 (or 3.12/3.11) interpreter command + prefix args.
/// Strictly rejects Python < 3.11 or >= 3.15 (D-001).
fn find_supported_python() -> Option<(PathBuf, Vec<String>, String)> {
    // 1. Prefer canonical Windows `py.exe` launcher targeting 3.13 explicitly, then 3.12 / 3.11.
    let py_launcher = {
        #[cfg(windows)]
        let canonical = {
            let p = PathBuf::from(r"C:\Windows\py.exe");
            if p.is_file() {
                Some(p)
            } else {
                None
            }
        };
        #[cfg(not(windows))]
        let canonical: Option<PathBuf> = None;
        canonical.or_else(|| resolve_in_path("py"))
    };
    if let Some(launcher) = py_launcher {
        for tag in ["-3.13", "-3.12", "-3.11"] {
            let mut cmd = Command::new(&launcher);
            clear_python_env(&mut cmd);
            cmd.args([tag, "-I", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"]);
            if let Ok((true, stdout, _)) = run_command_capture(cmd, PROBE_TIMEOUT_SHORT) {
                let ver = stdout.trim().to_owned();
                if is_supported_python_version(&ver) {
                    return Some((launcher, vec![tag.to_owned()], ver));
                }
            }
        }
    }

    // 2. Check standard per-user & system install paths for Python 3.13 / 3.12 / 3.11.
    let mut paths = Vec::new();
    #[cfg(windows)]
    {
        if let Some(local) = env::var_os("LOCALAPPDATA") {
            let base = PathBuf::from(local).join("Programs").join("Python");
            paths.push(base.join("Python313").join("python.exe"));
            paths.push(base.join("Python312").join("python.exe"));
            paths.push(base.join("Python311").join("python.exe"));
        }
        paths.push(PathBuf::from(r"C:\Program Files\Python313\python.exe"));
        paths.push(PathBuf::from(r"C:\Program Files\Python312\python.exe"));
        paths.push(PathBuf::from(r"C:\Python313\python.exe"));
        paths.push(PathBuf::from(r"C:\Python312\python.exe"));
    }

    for path in paths {
        if !path.is_file() {
            continue;
        }
        let mut cmd = Command::new(&path);
        clear_python_env(&mut cmd);
        cmd.args(["-I", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"]);
        if let Ok((true, stdout, _)) = run_command_capture(cmd, PROBE_TIMEOUT_SHORT) {
            let ver = stdout.trim().to_owned();
            if is_supported_python_version(&ver) {
                return Some((path, Vec::new(), ver));
            }
        }
    }

    None
}

pub fn is_supported_python_version(version: &str) -> bool {
    let mut parts = version.trim().split('.');
    let Some(major) = parts.next().and_then(|p| p.parse::<u32>().ok()) else {
        return false;
    };
    let Some(minor) = parts.next().and_then(|p| p.parse::<u32>().ok()) else {
        return false;
    };
    major == 3 && (11..=14).contains(&minor)
}

fn is_not_symlink(path: &Path) -> bool {
    fs::symlink_metadata(path)
        .map(|meta| !meta.file_type().is_symlink())
        .unwrap_or(false)
}

fn verified_venv_python(backend_dir: &Path) -> Option<PathBuf> {
    if !is_not_symlink(backend_dir) {
        return None;
    }
    let venv_dir = backend_dir.join(".venv");
    if !venv_dir.join("pyvenv.cfg").is_file() || !is_not_symlink(&venv_dir) {
        return None;
    }
    let venv_py = venv_python_path(backend_dir);
    if !venv_py.is_file() {
        return None;
    }
    let canon_backend = backend_dir.canonicalize().ok()?;
    let canon_venv = venv_dir.canonicalize().ok()?;
    if !canon_venv.starts_with(&canon_backend) {
        return None;
    }
    let canon_py = venv_py.canonicalize().ok()?;
    if !canon_py.starts_with(&canon_venv) {
        return None;
    }
    Some(strip_windows_verbatim_prefix(canon_py))
}

// --- Individual Runtime Checks ---

fn check_python_item() -> RuntimeItemReport {
    match find_supported_python() {
        Some((_, _, ver)) => RuntimeItemReport {
            id: RuntimeId::Python,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Verified,
            required: true,
            version: Some(ver.clone()),
            detail: format!("Python {ver} detected (compatible with PyTorch CUDA wheels)."),
            can_install: false,
            can_start: false,
        },
        None => RuntimeItemReport {
            id: RuntimeId::Python,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: "Python 3.11–3.13 not found. Python 3.15+ is unsupported by PyTorch CUDA wheels (D-001).".to_owned(),
            can_install: resolve_winget_executable().is_some(),
            can_start: false,
        },
    }
}

fn check_backend_venv_item(backend_dir: Option<&Path>) -> RuntimeItemReport {
    let Some(dir) = backend_dir else {
        return RuntimeItemReport {
            id: RuntimeId::BackendVenv,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Error,
            required: true,
            version: None,
            detail: "Could not locate backend/ directory next to FOOTBALL AI.exe.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };

    let Some(venv_py) = verified_venv_python(dir) else {
        return RuntimeItemReport {
            id: RuntimeId::BackendVenv,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: "backend/.venv has not been created yet.".to_owned(),
            can_install: find_supported_python().is_some(),
            can_start: false,
        };
    };

    let mut cmd = Command::new(&venv_py);
    clear_python_env(&mut cmd);
    cmd.current_dir(dir).args([
        "-I",
        "-c",
        "import sys, fastapi, uvicorn, cv2, ultralytics, lap; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')",
    ]);

    match run_command_capture(cmd, PROBE_TIMEOUT_VENV) {
        Ok((true, stdout, _)) => {
            let ver = stdout.trim().to_owned();
            if is_supported_python_version(&ver) {
                RuntimeItemReport {
                    id: RuntimeId::BackendVenv,
                    group: RuntimeGroup::Recommended,
                    status: RuntimeStatus::Verified,
                    required: true,
                    version: Some(ver.clone()),
                    detail: format!(
                        "backend/.venv ready (Python {ver}, FastAPI + OpenCV + YOLO + lap)."
                    ),
                    can_install: false,
                    can_start: false,
                }
            } else {
                RuntimeItemReport {
                    id: RuntimeId::BackendVenv,
                    group: RuntimeGroup::Recommended,
                    status: RuntimeStatus::Missing,
                    required: true,
                    version: Some(ver.clone()),
                    detail: format!(
                        "backend/.venv uses unsupported Python {ver} (requires 3.11–3.13)."
                    ),
                    can_install: find_supported_python().is_some(),
                    can_start: false,
                }
            }
        }
        Ok((false, _, stderr)) => {
            let reason = stderr
                .lines()
                .rev()
                .find(|l| !l.trim().is_empty())
                .map(sanitize_log_line)
                .unwrap_or_else(|| "missing core/CV packages".to_owned());
            RuntimeItemReport {
                id: RuntimeId::BackendVenv,
                group: RuntimeGroup::Recommended,
                status: RuntimeStatus::Missing,
                required: true,
                version: None,
                detail: format!("backend/.venv exists but packages are incomplete: {reason}"),
                can_install: true,
                can_start: false,
            }
        }
        Err(err) => RuntimeItemReport {
            id: RuntimeId::BackendVenv,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Error,
            required: true,
            version: None,
            detail: format!("Failed to verify backend/.venv: {err}"),
            can_install: true,
            can_start: false,
        },
    }
}

fn evaluate_torch_status(probe: &TorchProbeOutput, gpu: &GpuHardwareInfo) -> RuntimeItemReport {
    let ver = sanitize_log_line(&probe.version);
    if gpu.available {
        if probe.cuda_available {
            let cuda_tag = probe
                .cuda_version
                .as_deref()
                .map(sanitize_log_line)
                .filter(|s| !s.is_empty())
                .unwrap_or_else(|| "enabled".to_owned());
            return RuntimeItemReport {
                id: RuntimeId::Pytorch,
                group: RuntimeGroup::Recommended,
                status: RuntimeStatus::Verified,
                required: true,
                version: Some(ver.clone()),
                detail: format!("PyTorch {ver} with CUDA {cuda_tag} active."),
                can_install: false,
                can_start: false,
            };
        }
        return RuntimeItemReport {
            id: RuntimeId::Pytorch,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: Some(ver.clone()),
            detail: format!(
                "CPU-only PyTorch {ver} detected on NVIDIA GPU; install CUDA build for GPU acceleration."
            ),
            can_install: true,
            can_start: false,
        };
    }

    RuntimeItemReport {
        id: RuntimeId::Pytorch,
        group: RuntimeGroup::Recommended,
        status: RuntimeStatus::Verified,
        required: true,
        version: Some(ver.clone()),
        detail: format!("PyTorch {ver} ready (CPU mode)."),
        can_install: false,
        can_start: false,
    }
}

fn probe_torch_in_venv(venv_py: &Path) -> Result<Option<TorchProbeOutput>, String> {
    let mut cmd = Command::new(venv_py);
    clear_python_env(&mut cmd);
    cmd.args([
        "-I",
        "-c",
        "import json, torch; print(json.dumps({'version': torch.__version__, 'cuda_available': bool(torch.cuda.is_available()), 'cuda_version': torch.version.cuda}))",
    ]);

    match run_command_capture(cmd, PROBE_TIMEOUT_TORCH) {
        Ok((true, stdout, _)) => serde_json::from_str::<TorchProbeOutput>(stdout.trim())
            .map(Some)
            .map_err(|_| "Unexpected PyTorch probe response.".to_owned()),
        Ok((false, _, _)) => Ok(None),
        Err(err) => Err(format!("Failed to probe PyTorch: {err}")),
    }
}

pub fn build_torch_cuda_pip_args(index_url: &str, force_reinstall: bool) -> Vec<&str> {
    let mut args = vec![
        "-I",
        "-m",
        "pip",
        "install",
        "--isolated",
        "--disable-pip-version-check",
        "--upgrade",
    ];
    if force_reinstall {
        args.push("--force-reinstall");
    }
    args.extend(["torch", "torchvision", "--index-url", index_url]);
    args
}

fn has_torch_site_package(backend_dir: &Path) -> bool {
    let venv_dir = backend_dir.join(".venv");
    #[cfg(windows)]
    {
        venv_dir
            .join("Lib")
            .join("site-packages")
            .join("torch")
            .exists()
    }
    #[cfg(not(windows))]
    {
        let lib_dir = venv_dir.join("lib");
        let Ok(entries) = fs::read_dir(lib_dir) else {
            return false;
        };
        entries.flatten().any(|entry| {
            entry.file_name().to_string_lossy().starts_with("python")
                && entry.path().join("site-packages").join("torch").exists()
        })
    }
}

fn should_force_reinstall_cuda_torch(
    existing: Option<&TorchProbeOutput>,
    torch_dir_present: bool,
) -> bool {
    match existing {
        Some(probe) => !probe.cuda_available || probe.version.contains("+cpu"),
        None => torch_dir_present,
    }
}

fn verify_cuda_torch_available(venv_py: &Path) -> Result<TorchProbeOutput, String> {
    match probe_torch_in_venv(venv_py)? {
        Some(probe) if probe.cuda_available => Ok(probe),
        Some(probe) => Err(format!(
            "PyTorch {} installed, but torch.cuda.is_available() is False.",
            sanitize_log_line(&probe.version)
        )),
        None => Err("PyTorch failed to import after CUDA installation.".to_owned()),
    }
}

fn install_cuda_pytorch_wheels(
    app: &AppHandle,
    manager: &RuntimeManager,
    id: RuntimeId,
    backend_dir: &Path,
    venv_py: &Path,
    gpu: &GpuHardwareInfo,
    initial_force_reinstall: bool,
) -> Result<(), String> {
    let indices = select_cuda_wheel_indices(gpu.driver_version.as_deref());
    let mut last_err = String::new();
    let mut force_reinstall = initial_force_reinstall;

    for index_url in indices {
        let mode_note = if force_reinstall {
            " (force-reinstall)"
        } else {
            ""
        };
        emit_progress(
            app,
            id,
            "pytorch-cuda",
            &format!("Installing CUDA PyTorch from {index_url}{mode_note}..."),
            "system",
            false,
            None,
        );
        let mut cmd = Command::new(venv_py);
        clear_python_env(&mut cmd);
        clear_pip_env(&mut cmd);
        cmd.args(build_torch_cuda_pip_args(index_url, force_reinstall));
        match run_streaming_command(app, manager, id, "pip-torch", cmd) {
            Ok(()) => match verify_cuda_torch_available(venv_py) {
                Ok(probe) => {
                    let cuda_tag = probe
                        .cuda_version
                        .as_deref()
                        .map(sanitize_log_line)
                        .filter(|s| !s.is_empty())
                        .unwrap_or_else(|| "enabled".to_owned());
                    emit_progress(
                        app,
                        id,
                        "pytorch-cuda",
                        &format!(
                            "Verified CUDA PyTorch {} (CUDA {cuda_tag}, torch.cuda.is_available() == True).",
                            sanitize_log_line(&probe.version)
                        ),
                        "system",
                        false,
                        None,
                    );
                    return Ok(());
                }
                Err(verify_err) => {
                    emit_progress(app, id, "pytorch-cuda", &verify_err, "stderr", false, None);
                    last_err = verify_err;
                    force_reinstall = true;
                }
            },
            Err(err) => {
                if manager.is_shutting_down() {
                    return Err(err);
                }
                last_err = err;
                if has_torch_site_package(backend_dir) {
                    force_reinstall = true;
                }
            }
        }
    }
    Err(last_err)
}

fn check_pytorch_item(backend_dir: Option<&Path>, gpu: &GpuHardwareInfo) -> RuntimeItemReport {
    let Some(dir) = backend_dir else {
        return RuntimeItemReport {
            id: RuntimeId::Pytorch,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: "Waiting for backend/ directory.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };
    let Some(venv_py) = verified_venv_python(dir) else {
        return RuntimeItemReport {
            id: RuntimeId::Pytorch,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: "Install Backend Environment (.venv) first.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };

    match probe_torch_in_venv(&venv_py) {
        Ok(Some(probe)) => evaluate_torch_status(&probe, gpu),
        Ok(None) => RuntimeItemReport {
            id: RuntimeId::Pytorch,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: if gpu.available {
                "PyTorch not installed in backend/.venv (CUDA wheel recommended).".to_owned()
            } else {
                "PyTorch not installed in backend/.venv (CPU wheel fallback).".to_owned()
            },
            can_install: true,
            can_start: false,
        },
        Err(err) => RuntimeItemReport {
            id: RuntimeId::Pytorch,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Error,
            required: true,
            version: None,
            detail: err,
            can_install: true,
            can_start: false,
        },
    }
}

fn check_yolo_model_file(app_root: &Path) -> Result<u64, String> {
    let models_dir = app_root.join("models");
    let model_path = models_dir.join(YOLO_MODEL_FILENAME);
    if !model_path.exists() {
        return Err(format!("models/{YOLO_MODEL_FILENAME} not found."));
    }
    if !is_not_symlink(&models_dir) {
        return Err("Refused symlinked models/ directory.".to_owned());
    }
    let meta = fs::symlink_metadata(&model_path)
        .map_err(|e| format!("Failed to inspect {YOLO_MODEL_FILENAME}: {e}"))?;
    if !meta.file_type().is_file() {
        return Err(format!(
            "models/{YOLO_MODEL_FILENAME} must be a regular file."
        ));
    }
    let canon_root = app_root
        .canonicalize()
        .map_err(|e| format!("Failed to resolve app root: {e}"))?;
    let canon_models = models_dir
        .canonicalize()
        .map_err(|e| format!("Failed to resolve models/: {e}"))?;
    if !canon_models.starts_with(&canon_root) {
        return Err("Refused models/ resolving outside application root.".to_owned());
    }
    let canon_model = model_path
        .canonicalize()
        .map_err(|e| format!("Failed to resolve {YOLO_MODEL_FILENAME}: {e}"))?;
    if !canon_model.starts_with(&canon_models) {
        return Err("Refused YOLO weights resolving outside models/.".to_owned());
    }
    let len = meta.len();
    if len < MIN_YOLO_MODEL_BYTES {
        return Err(format!(
            "models/{YOLO_MODEL_FILENAME} appears incomplete ({len} bytes)."
        ));
    }
    Ok(len)
}

fn check_yolo_model_item(app_root: Option<&Path>) -> RuntimeItemReport {
    let Some(root) = app_root else {
        return RuntimeItemReport {
            id: RuntimeId::YoloModel,
            group: RuntimeGroup::Recommended,
            status: RuntimeStatus::Missing,
            required: true,
            version: None,
            detail: "Waiting for application root directory.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };

    match check_yolo_model_file(root) {
        Ok(bytes) => {
            let mb = (bytes as f64) / (1024.0 * 1024.0);
            RuntimeItemReport {
                id: RuntimeId::YoloModel,
                group: RuntimeGroup::Recommended,
                status: RuntimeStatus::Verified,
                required: true,
                version: Some(format!("{mb:.1} MB")),
                detail: format!("models/{YOLO_MODEL_FILENAME} verified ({mb:.1} MB)."),
                can_install: false,
                can_start: false,
            }
        }
        Err(reason) => {
            let can_dl = verified_venv_python(&root.join("backend")).is_some();
            RuntimeItemReport {
                id: RuntimeId::YoloModel,
                group: RuntimeGroup::Recommended,
                status: RuntimeStatus::Missing,
                required: true,
                version: None,
                detail: reason,
                can_install: can_dl,
                can_start: false,
            }
        }
    }
}

fn check_ollama_item() -> RuntimeItemReport {
    if let Some(version) = probe_ollama_version(OLLAMA_VERSION_TIMEOUT) {
        return RuntimeItemReport {
            id: RuntimeId::Ollama,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Running,
            required: false,
            version: Some(version.clone()),
            detail: format!("Ollama {version} running on http://127.0.0.1:11434."),
            can_install: false,
            can_start: false,
        };
    }

    if resolve_ollama_executable().is_some() {
        return RuntimeItemReport {
            id: RuntimeId::Ollama,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Verified,
            required: false,
            version: None,
            detail: "Ollama installed; service is currently stopped.".to_owned(),
            can_install: false,
            can_start: true,
        };
    }

    RuntimeItemReport {
        id: RuntimeId::Ollama,
        group: RuntimeGroup::Optional,
        status: RuntimeStatus::Missing,
        required: false,
        version: None,
        detail: "Optional local LLM runtime for Grounded AI Chat and report narratives.".to_owned(),
        can_install: resolve_winget_executable().is_some(),
        can_start: false,
    }
}

fn check_qwen_model_item(ollama_running: bool) -> RuntimeItemReport {
    if ollama_running {
        if let Some(models) = probe_ollama_tags(OLLAMA_TAGS_TIMEOUT) {
            if models.iter().any(|name| matches_qwen_model(name)) {
                return RuntimeItemReport {
                    id: RuntimeId::QwenModel,
                    group: RuntimeGroup::Optional,
                    status: RuntimeStatus::Verified,
                    required: false,
                    version: Some(OLLAMA_MODEL_NAME.to_owned()),
                    detail: format!("{OLLAMA_MODEL_NAME} ready in local Ollama."),
                    can_install: false,
                    can_start: false,
                };
            }
            return RuntimeItemReport {
                id: RuntimeId::QwenModel,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Missing,
                required: false,
                version: None,
                detail: format!("{OLLAMA_MODEL_NAME} is not pulled yet."),
                can_install: resolve_ollama_executable().is_some(),
                can_start: false,
            };
        }
    }

    if let Some(ollama_exe) = resolve_ollama_executable() {
        let mut cmd = Command::new(&ollama_exe);
        cmd.arg("list");
        if let Ok((true, stdout, _)) = run_command_capture(cmd, PROBE_TIMEOUT_SHORT) {
            if stdout.lines().skip(1).any(|line| {
                line.split_whitespace()
                    .next()
                    .is_some_and(matches_qwen_model)
            }) {
                return RuntimeItemReport {
                    id: RuntimeId::QwenModel,
                    group: RuntimeGroup::Optional,
                    status: RuntimeStatus::Verified,
                    required: false,
                    version: Some(OLLAMA_MODEL_NAME.to_owned()),
                    detail: format!("{OLLAMA_MODEL_NAME} available in local Ollama."),
                    can_install: false,
                    can_start: false,
                };
            }
        }
        return RuntimeItemReport {
            id: RuntimeId::QwenModel,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: format!("{OLLAMA_MODEL_NAME} is not pulled yet."),
            can_install: true,
            can_start: false,
        };
    }

    RuntimeItemReport {
        id: RuntimeId::QwenModel,
        group: RuntimeGroup::Optional,
        status: RuntimeStatus::Missing,
        required: false,
        version: None,
        detail: "Install Ollama first to pull qwen3:1.7b.".to_owned(),
        can_install: false,
        can_start: false,
    }
}

fn matches_qwen_model(raw: &str) -> bool {
    let cleaned = raw.trim().to_ascii_lowercase();
    cleaned == OLLAMA_MODEL_NAME
}

fn check_ffprobe_item() -> RuntimeItemReport {
    let Some(exe) = resolve_ffprobe_executable() else {
        return RuntimeItemReport {
            id: RuntimeId::Ffprobe,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Optional media probing tool for strict video metadata validation.".to_owned(),
            can_install: resolve_winget_executable().is_some(),
            can_start: false,
        };
    };

    let mut cmd = Command::new(exe);
    cmd.arg("-version");
    match run_command_capture(cmd, PROBE_TIMEOUT_SHORT) {
        Ok((true, stdout, _)) => {
            let first = stdout
                .lines()
                .next()
                .map(sanitize_log_line)
                .unwrap_or_default();
            let ver = first
                .split_whitespace()
                .nth(2)
                .map(str::to_owned)
                .filter(|s| !s.is_empty());
            RuntimeItemReport {
                id: RuntimeId::Ffprobe,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Verified,
                required: false,
                version: ver,
                detail: if first.is_empty() {
                    "ffprobe detected.".to_owned()
                } else {
                    first
                },
                can_install: false,
                can_start: false,
            }
        }
        _ => RuntimeItemReport {
            id: RuntimeId::Ffprobe,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Error,
            required: false,
            version: None,
            detail: "ffprobe found on disk but failed to run.".to_owned(),
            can_install: resolve_winget_executable().is_some(),
            can_start: false,
        },
    }
}

const OCR_PROBE_SCRIPT: &str = "import importlib.metadata, importlib.util, json\n\
has_r = importlib.util.find_spec('rapidocr') is not None\n\
has_o = importlib.util.find_spec('onnxruntime') is not None\n\
rv = importlib.metadata.version('rapidocr') if has_r else None\n\
ov = importlib.metadata.version('onnxruntime') if has_o else None\n\
print(json.dumps({'rapidocr': rv, 'onnxruntime': ov, 'ok': bool(has_r and has_o)}))\n";

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
struct OcrProbeOutput {
    rapidocr: Option<String>,
    onnxruntime: Option<String>,
    ok: bool,
}

fn parse_ocr_probe_output(stdout: &str) -> Option<(String, bool)> {
    let line = stdout.lines().rev().find(|l| !l.trim().is_empty())?;
    let parsed: OcrProbeOutput = serde_json::from_str(line.trim()).ok()?;
    if !parsed.ok {
        return None;
    }
    let rv = parsed.rapidocr.as_deref()?;
    let ov = parsed.onnxruntime.as_deref()?;
    let major = rv
        .split('.')
        .next()
        .and_then(|s| s.parse::<u32>().ok())
        .unwrap_or(0);
    let version = format!("rapidocr {rv} · onnxruntime {ov}");
    Some((version, major >= 3))
}

fn check_ocr_item(backend_dir: Option<&Path>) -> RuntimeItemReport {
    let Some(dir) = backend_dir else {
        return RuntimeItemReport {
            id: RuntimeId::Ocr,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Backend directory not found.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };
    let Some(venv_py) = verified_venv_python(dir) else {
        return RuntimeItemReport {
            id: RuntimeId::Ocr,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Install Backend Environment (.venv) first before adding optional OCR."
                .to_owned(),
            can_install: false,
            can_start: false,
        };
    };

    let mut cmd = Command::new(&venv_py);
    cmd.args(["-I", "-c", OCR_PROBE_SCRIPT]);
    clear_python_env(&mut cmd);
    match run_command_capture(cmd, PROBE_TIMEOUT_VENV) {
        Ok((true, stdout, _)) => match parse_ocr_probe_output(&stdout) {
            Some((version, true)) => RuntimeItemReport {
                id: RuntimeId::Ocr,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Verified,
                required: false,
                version: Some(version),
                detail: "CPU-only RapidOCR v3 + ONNX Runtime ready (zero GPU VRAM).".to_owned(),
                can_install: false,
                can_start: false,
            },
            Some((version, false)) => RuntimeItemReport {
                id: RuntimeId::Ocr,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Missing,
                required: false,
                version: Some(version),
                detail: "rapidocr>=3.0 is required for Python 3.13+ lineup & scoreboard OCR."
                    .to_owned(),
                can_install: true,
                can_start: false,
            },
            None => RuntimeItemReport {
                id: RuntimeId::Ocr,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Missing,
                required: false,
                version: None,
                detail:
                    "Optional CPU-only OCR extra (.[ocr]) not installed. One-click install available."
                        .to_owned(),
                can_install: true,
                can_start: false,
            },
        },
        _ => RuntimeItemReport {
            id: RuntimeId::Ocr,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Could not verify optional OCR packages in backend/.venv.".to_owned(),
            can_install: true,
            can_start: false,
        },
    }
}

const AUDIO_PROBE_SCRIPT: &str = "import importlib.metadata, importlib.util, json\n\
has_fw = importlib.util.find_spec('faster_whisper') is not None\n\
has_ct = importlib.util.find_spec('ctranslate2') is not None\n\
fv = importlib.metadata.version('faster-whisper') if has_fw else None\n\
cv = importlib.metadata.version('ctranslate2') if has_ct else None\n\
print(json.dumps({'faster_whisper': fv, 'ctranslate2': cv, 'ok': bool(has_fw)}))\n";

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
struct AudioProbeOutput {
    faster_whisper: Option<String>,
    ctranslate2: Option<String>,
    ok: bool,
}

fn parse_audio_probe_output(stdout: &str) -> Option<(String, bool)> {
    let line = stdout.lines().rev().find(|l| !l.trim().is_empty())?;
    let parsed: AudioProbeOutput = serde_json::from_str(line.trim()).ok()?;
    if !parsed.ok {
        return None;
    }
    let fv = parsed.faster_whisper.as_deref()?;
    let major = fv
        .split('.')
        .next()
        .and_then(|s| s.parse::<u32>().ok())
        .unwrap_or(0);
    let version = match parsed.ctranslate2.as_deref() {
        Some(cv) if !cv.is_empty() => format!("faster-whisper {fv} · ctranslate2 {cv}"),
        _ => format!("faster-whisper {fv}"),
    };
    Some((version, major >= 1))
}

fn check_audio_item(backend_dir: Option<&Path>) -> RuntimeItemReport {
    let Some(dir) = backend_dir else {
        return RuntimeItemReport {
            id: RuntimeId::Audio,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Backend directory not found.".to_owned(),
            can_install: false,
            can_start: false,
        };
    };
    let Some(venv_py) = verified_venv_python(dir) else {
        return RuntimeItemReport {
            id: RuntimeId::Audio,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Install Backend Environment (.venv) first before adding optional Audio ASR."
                .to_owned(),
            can_install: false,
            can_start: false,
        };
    };

    let mut cmd = Command::new(&venv_py);
    cmd.args(["-I", "-c", AUDIO_PROBE_SCRIPT]);
    clear_python_env(&mut cmd);
    match run_command_capture(cmd, PROBE_TIMEOUT_VENV) {
        Ok((true, stdout, _)) => match parse_audio_probe_output(&stdout) {
            Some((version, true)) => RuntimeItemReport {
                id: RuntimeId::Audio,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Verified,
                required: false,
                version: Some(version),
                detail: "CPU INT8 faster-whisper ready for Vietnamese commentary (zero GPU VRAM)."
                    .to_owned(),
                can_install: false,
                can_start: false,
            },
            Some((version, false)) => RuntimeItemReport {
                id: RuntimeId::Audio,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Missing,
                required: false,
                version: Some(version),
                detail: "faster-whisper>=1.1 is required for CPU INT8 commentary ASR.".to_owned(),
                can_install: true,
                can_start: false,
            },
            None => RuntimeItemReport {
                id: RuntimeId::Audio,
                group: RuntimeGroup::Optional,
                status: RuntimeStatus::Missing,
                required: false,
                version: None,
                detail: "Optional CPU INT8 Audio ASR extra (.[audio]) not installed. One-click install available."
                    .to_owned(),
                can_install: true,
                can_start: false,
            },
        },
        _ => RuntimeItemReport {
            id: RuntimeId::Audio,
            group: RuntimeGroup::Optional,
            status: RuntimeStatus::Missing,
            required: false,
            version: None,
            detail: "Could not verify optional Audio ASR packages in backend/.venv.".to_owned(),
            can_install: true,
            can_start: false,
        },
    }
}

// --- Raw Loopback TCP Probes for Ollama ---

fn loopback_http_get(path: &str, timeout: Duration) -> Option<Vec<u8>> {
    let addr = SocketAddr::new(IpAddr::V4(Ipv4Addr::LOCALHOST), OLLAMA_PORT);
    let deadline = Instant::now() + timeout;
    let mut stream = TcpStream::connect_timeout(&addr, timeout).ok()?;

    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return None;
    }
    let _ = stream.set_write_timeout(Some(remaining));

    let req = format!(
        "GET {path} HTTP/1.0\r\nHost: {OLLAMA_HOST}:{OLLAMA_PORT}\r\nAccept: application/json\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(req.as_bytes()).ok()?;

    let mut raw = Vec::new();
    let mut buf = [0u8; 2048];
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return None;
        }
        let _ = stream.set_read_timeout(Some(remaining));
        match stream.read(&mut buf) {
            Ok(0) => break,
            Ok(n) => {
                let left = MAX_HTTP_RESPONSE_BYTES.saturating_sub(raw.len());
                if left == 0 {
                    return None;
                }
                raw.extend_from_slice(&buf[..n.min(left)]);
            }
            Err(e) if e.kind() == ErrorKind::Interrupted => continue,
            Err(_) => return None,
        }
    }
    Some(raw)
}

fn parse_http_json_body(raw: &[u8]) -> Option<serde_json::Value> {
    if raw.len() > MAX_HTTP_RESPONSE_BYTES {
        return None;
    }
    let text = String::from_utf8_lossy(raw);
    let (head, body) = text.split_once("\r\n\r\n")?;
    let status_line = head.lines().next()?.trim();
    let mut parts = status_line.split_ascii_whitespace();
    let proto = parts.next()?;
    let code = parts.next()?;
    if !matches!(proto, "HTTP/1.0" | "HTTP/1.1") || code != "200" {
        return None;
    }
    serde_json::from_str(body.trim()).ok()
}

pub fn parse_ollama_version_response(raw: &[u8]) -> Option<String> {
    let val = parse_http_json_body(raw)?;
    val.get("version")
        .and_then(|v| v.as_str())
        .map(sanitize_log_line)
        .filter(|s| !s.is_empty())
}

pub fn parse_ollama_tags_response(raw: &[u8]) -> Option<Vec<String>> {
    let val = parse_http_json_body(raw)?;
    let arr = val.get("models")?.as_array()?;
    Some(
        arr.iter()
            .filter_map(|item| item.get("name").and_then(|v| v.as_str()))
            .map(sanitize_log_line)
            .collect(),
    )
}

fn probe_ollama_version(timeout: Duration) -> Option<String> {
    let raw = loopback_http_get("/api/version", timeout)?;
    parse_ollama_version_response(&raw)
}

fn probe_ollama_tags(timeout: Duration) -> Option<Vec<String>> {
    let raw = loopback_http_get("/api/tags", timeout)?;
    parse_ollama_tags_response(&raw)
}

// --- Allowlisted Install Actions ---

fn install_winget_package(
    app: &AppHandle,
    manager: &RuntimeManager,
    id: RuntimeId,
    package_id: &'static str,
) -> Result<(), String> {
    let winget = resolve_winget_executable().ok_or_else(|| {
        "Windows Package Manager (winget.exe) is not available on this system.".to_owned()
    })?;
    let mut cmd = Command::new(winget);
    cmd.args([
        "install",
        "--id",
        package_id,
        "--source",
        "winget",
        "-e",
        "--accept-package-agreements",
        "--accept-source-agreements",
        "--silent",
    ]);
    run_streaming_command(app, manager, id, "winget", cmd)
}

fn install_python(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    install_winget_package(app, manager, RuntimeId::Python, "Python.Python.3.13")
}

fn install_ollama(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    install_winget_package(app, manager, RuntimeId::Ollama, "Ollama.Ollama")
}

fn install_ffprobe(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    install_winget_package(app, manager, RuntimeId::Ffprobe, "Gyan.FFmpeg")
}

struct TempConstraintsFile {
    path: PathBuf,
}

fn random_temp_hex() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    #[cfg(windows)]
    {
        use windows_sys::Win32::Security::Cryptography::{
            BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG,
        };
        let status = unsafe {
            BCryptGenRandom(
                std::ptr::null_mut(),
                bytes.as_mut_ptr(),
                bytes.len() as u32,
                BCRYPT_USE_SYSTEM_PREFERRED_RNG,
            )
        };
        if status != 0 {
            return Err("CSPRNG failed generating temp constraints filename.".to_owned());
        }
    }
    #[cfg(not(windows))]
    {
        let mut f = fs::File::open("/dev/urandom")
            .map_err(|e| format!("Failed opening /dev/urandom: {e}"))?;
        f.read_exact(&mut bytes)
            .map_err(|e| format!("Failed reading /dev/urandom: {e}"))?;
    }
    let mut hex = String::with_capacity(32);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut hex, "{b:02x}");
    }
    Ok(hex)
}

impl TempConstraintsFile {
    fn write_opencv_pin(version: &str) -> Result<Self, String> {
        let pin = format_opencv_constraints_content(version).ok_or_else(|| {
            "Invalid opencv-python version string for constraints file.".to_owned()
        })?;
        let tmp_dir = validate_existing_folder(&env::temp_dir())?;
        for _ in 0..8 {
            let token = random_temp_hex()?;
            let path = tmp_dir.join(format!("fai-ocr-constraints-{token}.txt"));
            let mut opts = fs::OpenOptions::new();
            opts.write(true).create_new(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                opts.mode(0o600);
            }
            match opts.open(&path) {
                Ok(mut file) => {
                    if let Err(err) = file
                        .write_all(pin.as_bytes())
                        .and_then(|()| file.sync_all())
                    {
                        drop(file);
                        let _ = fs::remove_file(&path);
                        return Err(format!("Failed to write pip constraints file: {err}"));
                    }
                    return Ok(Self { path });
                }
                Err(e) if e.kind() == ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(format!("Failed to create pip constraints file: {e}")),
            }
        }
        Err("Failed to allocate unique temporary pip constraints file.".to_owned())
    }
}

impl Drop for TempConstraintsFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.path);
    }
}

pub(crate) fn is_safe_pep440_version(raw: &str) -> bool {
    let trimmed = raw.trim();
    !trimmed.is_empty()
        && trimmed.len() <= 32
        && trimmed
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'+' | b'_' | b'-'))
}

pub(crate) fn format_opencv_constraints_content(version: &str) -> Option<String> {
    let trimmed = version.trim();
    if !is_safe_pep440_version(trimmed) {
        return None;
    }
    Some(format!("opencv-python=={trimmed}\n"))
}

fn probe_installed_opencv_version(venv_py: &Path) -> Option<String> {
    let mut cmd = Command::new(venv_py);
    cmd.args([
        "-I",
        "-c",
        "import importlib.metadata; print(importlib.metadata.version('opencv-python'))",
    ]);
    clear_python_env(&mut cmd);
    let (ok, stdout, _) = run_command_capture(cmd, PROBE_TIMEOUT_SHORT).ok()?;
    if !ok {
        return None;
    }
    let line = stdout.lines().rev().find(|l| !l.trim().is_empty())?.trim();
    is_safe_pep440_version(line).then(|| line.to_owned())
}

fn build_pip_extra_command(
    venv_py: &Path,
    backend_dir: &Path,
    extra: &str,
    constraints_path: Option<&Path>,
) -> Command {
    let mut cmd = Command::new(venv_py);
    cmd.args([
        "-I",
        "-m",
        "pip",
        "install",
        "--isolated",
        "--disable-pip-version-check",
        "--no-input",
        "--upgrade-strategy",
        "only-if-needed",
    ]);
    if let Some(cpath) = constraints_path {
        cmd.arg("-c").arg(cpath);
    }
    cmd.args(["-e", extra]).current_dir(backend_dir);
    clear_python_env(&mut cmd);
    clear_pip_env(&mut cmd);
    cmd
}

struct OptionalExtraSpec<'a> {
    id: RuntimeId,
    extra: &'a str,
    stage: &'a str,
    prereq_msg: &'a str,
    install_msg: &'a str,
}

fn install_optional_pip_extra(
    app: &AppHandle,
    manager: &RuntimeManager,
    backend_mgr: &BackendManager,
    spec: OptionalExtraSpec<'_>,
) -> Result<(), String> {
    let OptionalExtraSpec {
        id,
        extra,
        stage,
        prereq_msg,
        install_msg,
    } = spec;
    let backend_dir = locate_backend_dir()?;
    let venv_py = verified_venv_python(&backend_dir).ok_or_else(|| prereq_msg.to_owned())?;
    let clean_backend = strip_windows_verbatim_prefix(backend_dir.clone());

    // Stop the managed backend (and its Win32 Job child CV/live workers) so Windows releases
    // locked native extensions like `cv2.pyd` before pip modifies site-packages.
    let was_managed = backend_mgr.stop_managed_for_maintenance();
    if was_managed {
        emit_progress(
            app,
            id,
            "stop-backend",
            "Stopping managed backend to release locked native extensions (cv2.pyd)...",
            "system",
            false,
            None,
        );
        thread::sleep(Duration::from_millis(300));
    } else if matches!(
        probe_health(
            DEFAULT_BACKEND_HOST,
            DEFAULT_BACKEND_PORT,
            Duration::from_millis(400),
        ),
        HealthProbeResult::HealthyFootballAi { .. }
    ) {
        emit_progress(
            app,
            id,
            "warning",
            "An external FOOTBALL AI backend is still running on 127.0.0.1:8000 and may lock native extensions. Stop it if installation fails with Access is denied.",
            "stderr",
            false,
            None,
        );
    }

    let install_result: Result<(), String> = {
        let constraints = probe_installed_opencv_version(&venv_py).and_then(|ver| {
            emit_progress(
                app,
                id,
                "pin-opencv",
                &format!("Pinning existing opencv-python=={ver} to avoid redundant upgrade."),
                "system",
                false,
                None,
            );
            TempConstraintsFile::write_opencv_pin(&ver).ok()
        });

        emit_progress(app, id, stage, install_msg, "system", false, None);
        let first_cmd = build_pip_extra_command(
            &venv_py,
            &clean_backend,
            extra,
            constraints.as_ref().map(|c| c.path.as_path()),
        );
        match run_streaming_command(app, manager, id, stage, first_cmd) {
            Ok(()) => Ok(()),
            Err(first_err) if constraints.is_some() && !manager.is_shutting_down() => {
                drop(constraints);
                emit_progress(
                    app,
                    id,
                    &format!("{stage}-retry"),
                    "Retrying install without opencv-python constraint...",
                    "system",
                    false,
                    None,
                );
                let retry_cmd = build_pip_extra_command(&venv_py, &clean_backend, extra, None);
                run_streaming_command(app, manager, id, stage, retry_cmd)
                    .map_err(|retry_err| format!("{first_err} (retry: {retry_err})"))
            }
            Err(err) => Err(err),
        }
    };

    // Always restart the managed backend afterward (even if pip failed) unless closing.
    if was_managed && !manager.is_shutting_down() {
        emit_progress(
            app,
            id,
            "restart-backend",
            "Restarting managed backend...",
            "system",
            false,
            None,
        );
        if let Err(restart_err) = backend_mgr.start_or_attach() {
            emit_progress(
                app,
                id,
                "restart-backend",
                &format!("Backend restart warning: {restart_err}"),
                "stderr",
                false,
                None,
            );
        }
    }

    install_result
}

fn install_ocr(
    app: &AppHandle,
    manager: &RuntimeManager,
    backend_mgr: &BackendManager,
) -> Result<(), String> {
    install_optional_pip_extra(
        app,
        manager,
        backend_mgr,
        OptionalExtraSpec {
            id: RuntimeId::Ocr,
            extra: ".[ocr]",
            stage: "pip-ocr",
            prereq_msg: "Backend Environment (.venv) must be installed before adding OCR.",
            install_msg:
                "Installing optional CPU-only rapidocr>=3.0 + onnxruntime (preserving CUDA torch)...",
        },
    )
}

fn install_audio(
    app: &AppHandle,
    manager: &RuntimeManager,
    backend_mgr: &BackendManager,
) -> Result<(), String> {
    install_optional_pip_extra(
        app,
        manager,
        backend_mgr,
        OptionalExtraSpec {
            id: RuntimeId::Audio,
            extra: ".[audio]",
            stage: "pip-audio",
            prereq_msg: "Backend Environment (.venv) must be installed before adding Audio ASR.",
            install_msg:
                "Installing optional CPU INT8 faster-whisper>=1.1 (preserving CUDA torch)...",
        },
    )
}

// --- Allowlisted Open Folder ---

fn is_not_reparse_dir(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if !meta.file_type().is_dir() || meta.file_type().is_symlink() {
        return false;
    }
    #[cfg(windows)]
    if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
        return false;
    }
    true
}

/// Strictly validates that `candidate` is an existing regular (non-symlink/non-reparse)
/// local directory, rejecting UNC paths and control/NUL characters.
pub(crate) fn validate_existing_folder(candidate: &Path) -> Result<PathBuf, String> {
    if !candidate.exists() {
        return Err("Target runtime folder does not exist yet.".to_owned());
    }
    if !is_not_reparse_dir(candidate) {
        return Err("Refused to open symlink, junction, or non-directory path.".to_owned());
    }
    let canon = candidate
        .canonicalize()
        .map_err(|e| format!("Failed to resolve runtime folder: {e}"))?;
    let clean = strip_windows_verbatim_prefix(canon);
    let as_str = clean
        .to_str()
        .ok_or_else(|| "Runtime folder path contains invalid UTF-8.".to_owned())?;
    if as_str.starts_with(r"\\") || as_str.chars().any(|c| c.is_control() || c == '\0') {
        return Err("Refused unsafe UNC or control-character folder path.".to_owned());
    }
    Ok(clean)
}

fn first_valid_folder_under(
    candidates: &[PathBuf],
    base_dir: Option<&Path>,
) -> Result<PathBuf, String> {
    let canon_base = match base_dir {
        Some(b) => Some(validate_existing_folder(b)?),
        None => None,
    };
    for candidate in candidates {
        if let Ok(valid) = validate_existing_folder(candidate) {
            // Check every relative segment inside base_dir for symlinks/junctions.
            if let Some(base) = canon_base.as_deref() {
                if !valid.starts_with(base) {
                    continue;
                }
                if let Ok(rel) = candidate.strip_prefix(base) {
                    let mut cur = base.to_path_buf();
                    let mut safe = true;
                    for comp in rel.components() {
                        cur.push(comp);
                        if !is_not_reparse_dir(&cur) {
                            safe = false;
                            break;
                        }
                    }
                    if !safe {
                        continue;
                    }
                }
            }
            return Ok(valid);
        }
    }
    Err("No installed folder was found for this runtime.".to_owned())
}

/// Maps a strictly allowlisted `RuntimeId` enum variant to its local directory on disk.
/// Never accepts arbitrary filesystem paths from the WebView.
pub fn resolve_runtime_folder_for_id(id: RuntimeId) -> Result<PathBuf, String> {
    let backend_dir = locate_backend_dir().ok();
    let app_root = backend_dir.as_deref().map(resolve_app_root);
    let local_app_data = env::var_os("LOCALAPPDATA").map(PathBuf::from);
    let user_profile = env::var_os("USERPROFILE").map(PathBuf::from);

    match id {
        RuntimeId::Python => {
            let mut candidates = Vec::new();
            if let Some((py_exe, _, _)) = find_supported_python() {
                if let Some(parent) = py_exe.parent() {
                    candidates.push(parent.to_path_buf());
                }
            }
            if let Some(dir) = backend_dir.as_deref() {
                candidates.push(dir.join(".venv").join("Scripts"));
                candidates.push(dir.to_path_buf());
            }
            first_valid_folder_under(&candidates, None)
        }
        RuntimeId::BackendVenv => {
            let dir = backend_dir
                .as_deref()
                .ok_or_else(|| "Backend directory not found.".to_owned())?;
            let candidates = [dir.join(".venv"), dir.to_path_buf()];
            first_valid_folder_under(&candidates, Some(dir))
        }
        RuntimeId::Pytorch => {
            let dir = backend_dir
                .as_deref()
                .ok_or_else(|| "Backend directory not found.".to_owned())?;
            let sp = dir.join(".venv").join("Lib").join("site-packages");
            let candidates = [sp.join("torch"), sp, dir.join(".venv"), dir.to_path_buf()];
            first_valid_folder_under(&candidates, Some(dir))
        }
        RuntimeId::YoloModel => {
            let root = app_root
                .as_deref()
                .ok_or_else(|| "Application root directory not found.".to_owned())?;
            let candidates = [root.join("models"), root.to_path_buf()];
            first_valid_folder_under(&candidates, Some(root))
        }
        RuntimeId::Ollama => {
            let mut candidates = Vec::new();
            if let Some(exe) = resolve_ollama_executable() {
                if let Some(parent) = exe.parent() {
                    candidates.push(parent.to_path_buf());
                }
            }
            if let Some(lad) = local_app_data.as_deref() {
                candidates.push(lad.join("Programs").join("Ollama"));
            }
            if let Some(up) = user_profile.as_deref() {
                candidates.push(up.join(".ollama"));
            }
            first_valid_folder_under(&candidates, None)
        }
        RuntimeId::QwenModel => {
            let mut candidates = Vec::new();
            if let Some(env_models) = env::var_os("OLLAMA_MODELS") {
                candidates.push(PathBuf::from(env_models));
            }
            if let Some(up) = user_profile.as_deref() {
                candidates.push(up.join(".ollama").join("models"));
                candidates.push(up.join(".ollama"));
            }
            first_valid_folder_under(&candidates, None)
        }
        RuntimeId::Ffprobe => {
            let mut candidates = Vec::new();
            if let Some(exe) = resolve_ffprobe_executable() {
                if let Some(parent) = exe.parent() {
                    candidates.push(parent.to_path_buf());
                }
            }
            first_valid_folder_under(&candidates, None)
        }
        RuntimeId::Ocr => {
            let dir = backend_dir
                .as_deref()
                .ok_or_else(|| "Backend directory not found.".to_owned())?;
            let sp = dir.join(".venv").join("Lib").join("site-packages");
            let candidates = [
                sp.join("rapidocr"),
                sp,
                dir.join(".venv"),
                dir.to_path_buf(),
            ];
            first_valid_folder_under(&candidates, Some(dir))
        }
        RuntimeId::Audio => {
            let dir = backend_dir
                .as_deref()
                .ok_or_else(|| "Backend directory not found.".to_owned())?;
            let sp = dir.join(".venv").join("Lib").join("site-packages");
            let candidates = [
                sp.join("faster_whisper"),
                sp,
                dir.join(".venv"),
                dir.to_path_buf(),
            ];
            first_valid_folder_under(&candidates, Some(dir))
        }
    }
}

/// Opens the allowlisted local runtime folder directly in Windows Explorer (no shell).
pub fn open_runtime_folder(id: RuntimeId, limiter: &ExternalOpenLimiter) -> Result<(), String> {
    if !limiter.allow_now() {
        return Err("Please wait a moment before opening another folder.".to_owned());
    }
    let dir_path = resolve_runtime_folder_for_id(id)?;

    #[cfg(windows)]
    {
        // Prefer canonical fixed SystemRoot path instead of trusting mutable env vars.
        let canonical_explorer = PathBuf::from(r"C:\Windows\explorer.exe");
        let explorer_exe = if canonical_explorer.is_file() {
            canonical_explorer
        } else {
            return Err(
                "Windows Explorer (C:\\Windows\\explorer.exe) could not be found.".to_owned(),
            );
        };
        Command::new(explorer_exe)
            .arg(&dir_path)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("Failed to open runtime folder: {e}"))?;
        Ok(())
    }

    #[cfg(not(windows))]
    {
        let _ = dir_path;
        Err("Open folder is implemented for Windows targets.".to_owned())
    }
}

fn install_backend_venv(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    let backend_dir = locate_backend_dir()?;
    let venv_dir = backend_dir.join(".venv");

    if !venv_dir.join("pyvenv.cfg").is_file() || !venv_python_path(&backend_dir).is_file() {
        let (py_exe, py_prefix, ver) = find_supported_python().ok_or_else(|| {
            "Python 3.11–3.13 is required before creating backend/.venv.".to_owned()
        })?;
        emit_progress(
            app,
            RuntimeId::BackendVenv,
            "venv",
            &format!("Creating backend/.venv with Python {ver}..."),
            "system",
            false,
            None,
        );
        let mut cmd = Command::new(&py_exe);
        clear_python_env(&mut cmd);
        for arg in &py_prefix {
            cmd.arg(arg);
        }
        cmd.args(["-I", "-m", "venv"]).arg(&venv_dir);
        run_streaming_command(app, manager, RuntimeId::BackendVenv, "venv", cmd)?;
    }

    let venv_py = verified_venv_python(&backend_dir)
        .ok_or_else(|| "Created backend/.venv failed safety validation.".to_owned())?;

    let mut pip_upgrade = Command::new(&venv_py);
    clear_python_env(&mut pip_upgrade);
    clear_pip_env(&mut pip_upgrade);
    pip_upgrade.args([
        "-I",
        "-m",
        "pip",
        "install",
        "--isolated",
        "--disable-pip-version-check",
        "--upgrade",
        "pip",
    ]);
    run_streaming_command(
        app,
        manager,
        RuntimeId::BackendVenv,
        "pip-upgrade",
        pip_upgrade,
    )?;

    // Install CUDA torch + torchvision BEFORE `pip install -e ".[cv]"` so ultralytics
    // never downloads `torch+cpu` first on NVIDIA systems.
    let gpu = detect_nvidia_gpu();
    if gpu.available {
        let existing = probe_torch_in_venv(&venv_py).ok().flatten();
        if existing.as_ref().is_some_and(|p| p.cuda_available) {
            emit_progress(
                app,
                RuntimeId::BackendVenv,
                "pytorch-cuda",
                "CUDA PyTorch already verified in backend/.venv; keeping existing build.",
                "system",
                false,
                None,
            );
        } else {
            let force = should_force_reinstall_cuda_torch(
                existing.as_ref(),
                has_torch_site_package(&backend_dir),
            );
            install_cuda_pytorch_wheels(
                app,
                manager,
                RuntimeId::BackendVenv,
                &backend_dir,
                &venv_py,
                &gpu,
                force,
            )?;
        }
    }

    let mut install_deps = Command::new(&venv_py);
    clear_python_env(&mut install_deps);
    clear_pip_env(&mut install_deps);
    install_deps.current_dir(&backend_dir).args([
        "-I",
        "-m",
        "pip",
        "install",
        "--isolated",
        "--disable-pip-version-check",
        "-e",
        ".[cv]",
    ]);
    run_streaming_command(
        app,
        manager,
        RuntimeId::BackendVenv,
        "pip-install",
        install_deps,
    )
}

fn install_pytorch(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    let backend_dir = locate_backend_dir()?;
    let venv_py = verified_venv_python(&backend_dir).ok_or_else(|| {
        "Install Backend Environment (.venv) before installing PyTorch.".to_owned()
    })?;
    let gpu = detect_nvidia_gpu();

    if gpu.available {
        let existing = probe_torch_in_venv(&venv_py).ok().flatten();
        let force = should_force_reinstall_cuda_torch(
            existing.as_ref(),
            has_torch_site_package(&backend_dir),
        );
        install_cuda_pytorch_wheels(
            app,
            manager,
            RuntimeId::Pytorch,
            &backend_dir,
            &venv_py,
            &gpu,
            force,
        )
    } else {
        emit_progress(
            app,
            RuntimeId::Pytorch,
            "pytorch-cpu",
            "No NVIDIA GPU detected; installing CPU PyTorch...",
            "system",
            false,
            None,
        );
        let mut cmd = Command::new(&venv_py);
        clear_python_env(&mut cmd);
        clear_pip_env(&mut cmd);
        cmd.args([
            "-I",
            "-m",
            "pip",
            "install",
            "--isolated",
            "--disable-pip-version-check",
            "--upgrade",
            "torch",
            "torchvision",
        ]);
        run_streaming_command(app, manager, RuntimeId::Pytorch, "pip-torch-cpu", cmd)
    }
}

const YOLO_DOWNLOAD_SCRIPT: &str = concat!(
    "import os, sys\n",
    "from pathlib import Path\n",
    "models_dir = Path(sys.argv[1]).resolve()\n",
    "models_dir.mkdir(parents=True, exist_ok=True)\n",
    "os.chdir(str(models_dir))\n",
    "from ultralytics import YOLO, settings\n",
    "try:\n",
    "    settings.update({'sync': False})\n",
    "except Exception:\n",
    "    pass\n",
    "YOLO('yolo11n.pt')\n",
    "target = models_dir / 'yolo11n.pt'\n",
    "if target.is_symlink() or not target.is_file() or target.resolve().parent != models_dir or target.stat().st_size < 1_000_000:\n",
    "    raise RuntimeError('Downloaded yolo11n.pt missing, symlinked, or incomplete')\n",
    "print(f'Verified {target.name} ({target.stat().st_size / (1024 * 1024):.1f} MB)')\n",
);

fn install_yolo_model(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    let backend_dir = locate_backend_dir()?;
    let app_root = resolve_app_root(&backend_dir);
    let models_dir = app_root.join("models");
    if models_dir.exists() && !is_not_symlink(&models_dir) {
        return Err("Refused symlinked models/ directory.".to_owned());
    }
    fs::create_dir_all(&models_dir)
        .map_err(|e| format!("Failed to create models/ directory: {e}"))?;
    let canon_root = app_root
        .canonicalize()
        .map_err(|e| format!("Failed to resolve app root: {e}"))?;
    let canon_models = models_dir
        .canonicalize()
        .map_err(|e| format!("Failed to resolve models/ directory: {e}"))?;
    if !canon_models.starts_with(&canon_root) {
        return Err("Refused models/ resolving outside application root.".to_owned());
    }

    let venv_py = verified_venv_python(&backend_dir).ok_or_else(|| {
        "Install Backend Environment (.venv) before downloading yolo11n.pt.".to_owned()
    })?;

    let canon_models = strip_windows_verbatim_prefix(canon_models);
    let mut cmd = Command::new(&venv_py);
    clear_python_env(&mut cmd);
    cmd.args(["-I", "-c", YOLO_DOWNLOAD_SCRIPT])
        .arg(&canon_models);
    run_streaming_command(app, manager, RuntimeId::YoloModel, "download-yolo", cmd)
}

fn install_qwen_model(app: &AppHandle, manager: &RuntimeManager) -> Result<(), String> {
    if probe_ollama_version(OLLAMA_VERSION_TIMEOUT).is_none() {
        emit_progress(
            app,
            RuntimeId::QwenModel,
            "start-ollama",
            "Starting Ollama service before pulling qwen3:1.7b...",
            "system",
            false,
            None,
        );
        start_ollama_service()?;
    }

    let ollama_exe = resolve_ollama_executable()
        .ok_or_else(|| "Ollama executable was not found. Install Ollama first.".to_owned())?;
    let mut cmd = Command::new(ollama_exe);
    cmd.args(["pull", OLLAMA_MODEL_NAME]);
    run_streaming_command(app, manager, RuntimeId::QwenModel, "ollama-pull", cmd)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_nvidia_smi_csv_output() {
        let gpu = parse_nvidia_smi_csv("NVIDIA GeForce RTX 3050, 621.24, 6144 MiB\n");
        assert!(gpu.available);
        assert_eq!(gpu.name.as_deref(), Some("NVIDIA GeForce RTX 3050"));
        assert_eq!(gpu.driver_version.as_deref(), Some("621.24"));
        assert_eq!(gpu.vram_total_mb, Some(6144));

        let empty = parse_nvidia_smi_csv("");
        assert!(!empty.available);

        let bad = parse_nvidia_smi_csv("garbage");
        assert!(!bad.available);
    }

    #[test]
    fn accepts_any_cuda_enabled_pytorch_on_nvidia_host() {
        let gpu = GpuHardwareInfo {
            available: true,
            name: Some("NVIDIA GeForce RTX 3050".to_owned()),
            driver_version: Some("621.24".to_owned()),
            vram_total_mb: Some(6144),
        };
        let cu132 = TorchProbeOutput {
            version: "2.16.0+cu132".to_owned(),
            cuda_available: true,
            cuda_version: Some("13.2".to_owned()),
        };
        let item = evaluate_torch_status(&cu132, &gpu);
        assert_eq!(item.status, RuntimeStatus::Verified);
        assert!(!item.can_install);

        let cpu_only = TorchProbeOutput {
            version: "2.16.0+cpu".to_owned(),
            cuda_available: false,
            cuda_version: None,
        };
        let item_cpu_on_gpu = evaluate_torch_status(&cpu_only, &gpu);
        assert_eq!(item_cpu_on_gpu.status, RuntimeStatus::Missing);
        assert!(item_cpu_on_gpu.can_install);

        let no_gpu = GpuHardwareInfo {
            available: false,
            name: None,
            driver_version: None,
            vram_total_mb: None,
        };
        let item_cpu_ok = evaluate_torch_status(&cpu_only, &no_gpu);
        assert_eq!(item_cpu_ok.status, RuntimeStatus::Verified);
    }

    #[test]
    fn selects_verified_cuda_wheel_indices_by_driver_version() {
        assert_eq!(
            select_cuda_wheel_indices(Some("621.24"))[0],
            TORCH_INDEX_CU132
        );
        assert_eq!(
            select_cuda_wheel_indices(Some("572.16"))[0],
            TORCH_INDEX_CU128
        );
        assert_eq!(
            select_cuda_wheel_indices(Some("551.23"))[0],
            TORCH_INDEX_CU124
        );
        assert_eq!(select_cuda_wheel_indices(None)[0], TORCH_INDEX_CU124);
    }

    #[test]
    fn validates_python_version_range_strictly() {
        assert!(is_supported_python_version("3.13.6"));
        assert!(is_supported_python_version("3.12.10"));
        assert!(!is_supported_python_version("3.15.2"));
        assert!(!is_supported_python_version("3.10.9"));
        assert!(!is_supported_python_version("invalid"));
    }

    #[test]
    fn parses_ollama_http_responses_safely() {
        let ver_ok =
            b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{\"version\":\"0.40.25\"}";
        assert_eq!(
            parse_ollama_version_response(ver_ok).as_deref(),
            Some("0.40.25")
        );

        let tags_ok = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"models\":[{\"name\":\"qwen3:1.7b\"}]}";
        let tags = parse_ollama_tags_response(tags_ok).expect("valid tags");
        assert!(tags.iter().any(|m| matches_qwen_model(m)));

        let not_http = b"hello world";
        assert!(parse_ollama_version_response(not_http).is_none());
    }

    #[test]
    fn runtime_id_deserializes_strict_allowlist_only() {
        assert_eq!(
            serde_json::from_str::<RuntimeId>("\"backend_venv\"").unwrap(),
            RuntimeId::BackendVenv
        );
        assert_eq!(
            serde_json::from_str::<RuntimeId>("\"qwen_model\"").unwrap(),
            RuntimeId::QwenModel
        );
        assert!(serde_json::from_str::<RuntimeId>("\"cmd.exe\"").is_err());
        assert!(serde_json::from_str::<RuntimeId>("\"python && whoami\"").is_err());
    }

    #[test]
    fn sanitizes_ansi_and_control_characters_from_log_lines() {
        let raw = "\x1b[32mInstalling\x1b[0m\x07\x00 torch\x1b]0;title\x07 100%";
        assert_eq!(sanitize_log_line(raw), "Installing torch 100%");
    }

    #[test]
    fn builds_cuda_torch_pip_args_with_and_without_force_reinstall() {
        let fresh = build_torch_cuda_pip_args(TORCH_INDEX_CU132, false);
        assert!(fresh.contains(&"--upgrade"));
        assert!(!fresh.contains(&"--force-reinstall"));
        assert!(!fresh.contains(&"--no-deps"));
        assert!(fresh.contains(&"torch"));
        assert!(fresh.contains(&"torchvision"));
        assert!(fresh.contains(&"--index-url"));
        assert!(fresh.contains(&TORCH_INDEX_CU132));

        let forced = build_torch_cuda_pip_args(TORCH_INDEX_CU128, true);
        assert!(forced.contains(&"--force-reinstall"));
        assert!(!forced.contains(&"--no-deps"));
        assert!(forced.contains(&TORCH_INDEX_CU128));
    }

    #[test]
    fn determines_when_cuda_torch_requires_force_reinstall() {
        let cpu_plus = TorchProbeOutput {
            version: "2.16.0+cpu".to_owned(),
            cuda_available: false,
            cuda_version: None,
        };
        let cpu_pypi = TorchProbeOutput {
            version: "2.16.0".to_owned(),
            cuda_available: false,
            cuda_version: None,
        };
        let cuda_ok = TorchProbeOutput {
            version: "2.16.0+cu132".to_owned(),
            cuda_available: true,
            cuda_version: Some("13.2".to_owned()),
        };

        assert!(!should_force_reinstall_cuda_torch(None, false));
        assert!(should_force_reinstall_cuda_torch(None, true));
        assert!(should_force_reinstall_cuda_torch(Some(&cpu_plus), false));
        assert!(should_force_reinstall_cuda_torch(Some(&cpu_pypi), false));
        assert!(!should_force_reinstall_cuda_torch(Some(&cuda_ok), true));
    }

    #[test]
    fn formats_command_failure_with_optional_stderr_tail() {
        assert_eq!(
            format_command_failure(
                "pip-torch",
                "exit code: 1",
                Some("ERROR: No matching distribution found"),
            ),
            "Step 'pip-torch' exited with status exit code: 1: ERROR: No matching distribution found"
        );
        assert_eq!(
            format_command_failure("pip-torch", "exit code: 1", Some("   ")),
            "Step 'pip-torch' exited with status exit code: 1. Review the install log for details."
        );
        assert_eq!(
            format_command_failure("pip-install", "exit code: 2", None),
            "Step 'pip-install' exited with status exit code: 2. Review the install log for details."
        );
    }

    #[test]
    fn yolo_download_script_preserves_python_indentation() {
        assert!(YOLO_DOWNLOAD_SCRIPT.contains("\ntry:\n    settings.update({'sync': False})\n"));
        assert!(YOLO_DOWNLOAD_SCRIPT.contains("\nexcept Exception:\n    pass\n"));
        assert!(YOLO_DOWNLOAD_SCRIPT.contains(":\n    raise RuntimeError("));
    }

    #[test]
    fn parses_ocr_probe_output_and_serializes_runtime_id() {
        assert_eq!(serde_json::to_string(&RuntimeId::Ocr).unwrap(), "\"ocr\"");
        let v3 = r#"{"rapidocr":"3.1.2","onnxruntime":"1.21.0","ok":true}"#;
        assert_eq!(
            parse_ocr_probe_output(v3),
            Some(("rapidocr 3.1.2 · onnxruntime 1.21.0".to_owned(), true))
        );
        let v2 = r#"{"rapidocr":"2.0.0","onnxruntime":"1.19.0","ok":true}"#;
        assert_eq!(
            parse_ocr_probe_output(v2),
            Some(("rapidocr 2.0.0 · onnxruntime 1.19.0".to_owned(), false))
        );
        let missing = r#"{"rapidocr":null,"onnxruntime":"1.21.0","ok":false}"#;
        assert_eq!(parse_ocr_probe_output(missing), None);
    }

    #[test]
    fn validates_opencv_constraints_formatting_and_version_safety() {
        assert_eq!(
            format_opencv_constraints_content("4.11.0.86"),
            Some("opencv-python==4.11.0.86\n".to_owned())
        );
        assert_eq!(
            format_opencv_constraints_content("4.12.0+cu12"),
            Some("opencv-python==4.12.0+cu12\n".to_owned())
        );
        assert_eq!(format_opencv_constraints_content("4.11.0\nfoo==1"), None);
        assert_eq!(format_opencv_constraints_content("4.11.0; whoami"), None);
        assert_eq!(format_opencv_constraints_content(""), None);

        let tmp = TempConstraintsFile::write_opencv_pin("4.11.0.86").expect("write pin");
        let path = tmp.path.clone();
        assert!(path.is_file());
        assert_eq!(
            fs::read_to_string(&path).unwrap(),
            "opencv-python==4.11.0.86\n"
        );
        drop(tmp);
        assert!(!path.exists());
    }

    #[test]
    fn validates_existing_folder_and_rejects_files_or_missing() {
        let unique = env::temp_dir().join(format!(
            "fai_folder_test_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir_all(&unique).unwrap();
        let file_path = unique.join("file.txt");
        fs::write(&file_path, "x").unwrap();

        assert!(validate_existing_folder(&unique).is_ok());
        assert!(validate_existing_folder(&file_path).is_err());
        assert!(validate_existing_folder(&unique.join("missing")).is_err());

        let _ = fs::remove_dir_all(&unique);
    }

    #[test]
    fn parses_audio_probe_output_and_serializes_runtime_id() {
        assert_eq!(
            serde_json::to_string(&RuntimeId::Audio).unwrap(),
            "\"audio\""
        );
        let ok = r#"{"faster_whisper":"1.1.1","ctranslate2":"4.5.0","ok":true}"#;
        assert_eq!(
            parse_audio_probe_output(ok),
            Some(("faster-whisper 1.1.1 · ctranslate2 4.5.0".to_owned(), true))
        );
        let missing = r#"{"faster_whisper":null,"ctranslate2":null,"ok":false}"#;
        assert_eq!(parse_audio_probe_output(missing), None);
    }

    #[test]
    fn resolves_allowlisted_runtime_folders_in_workspace() {
        // At minimum, backend/ and models/ resolve cleanly in the local dev workspace.
        assert!(resolve_runtime_folder_for_id(RuntimeId::BackendVenv).is_ok());
        assert!(resolve_runtime_folder_for_id(RuntimeId::YoloModel).is_ok());
        assert!(resolve_runtime_folder_for_id(RuntimeId::Ocr).is_ok());
        assert!(resolve_runtime_folder_for_id(RuntimeId::Audio).is_ok());
    }
}
