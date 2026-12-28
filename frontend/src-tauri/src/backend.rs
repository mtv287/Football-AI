//! Local FastAPI backend lifecycle manager for the Tauri desktop shell.
//!
//! Startup policy:
//! - Probe `http://127.0.0.1:8000/health` directly over loopback TCP with a strict total deadline.
//! - If FOOTBALL AI is already healthy, attach without spawning or taking ownership.
//! - If another service occupies port 8000, fail clearly instead of attaching or killing it.
//! - Otherwise spawn `backend/.venv/Scripts/python.exe -E -s -m app.desktop_runner` (never global
//!   Python 3.15), assign it to a Win32 Job Object (`KILL_ON_JOB_CLOSE`), and poll `/health`.
//! - On shutdown, request graceful Uvicorn exit via stdin directive + EOF (running FastAPI's
//!   lifespan cleanup for CV workers & sync runs) with a 5 s ceiling before Job termination.
//! - Ollama (`127.0.0.1:11434`) is strictly external and never started or stopped here.

use std::collections::VecDeque;
use std::env;
use std::io::{ErrorKind, Read, Write};
use std::net::{IpAddr, Ipv4Addr, SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde::Serialize;

#[cfg(windows)]
use std::os::windows::io::AsHandle;
#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
use crate::win_job::WinJobObject;

pub const DEFAULT_BACKEND_HOST: &str = "127.0.0.1";
pub const DEFAULT_BACKEND_PORT: u16 = 8000;

const HEALTH_PROBE_TIMEOUT: Duration = Duration::from_millis(600);
const STARTUP_WAIT_TIMEOUT: Duration = Duration::from_secs(15);
const STARTUP_POLL_INTERVAL: Duration = Duration::from_millis(200);
const GRACEFUL_SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
const MAX_HEALTH_RESPONSE_BYTES: usize = 8 * 1024;
const MAX_STDERR_TAIL_BYTES: usize = 16 * 1024;
const MAX_STATUS_LINE_CHARS: usize = 160;
const MAX_VERSION_CHARS: usize = 64;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum HealthProbeResult {
    HealthyFootballAi { version: String },
    Unreachable,
    ForeignService { reason: String },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BackendPaths {
    pub backend_dir: PathBuf,
    pub venv_python: PathBuf,
}

#[derive(Debug, Clone, Serialize)]
pub struct BackendStatusSnapshot {
    pub mode: String,
    pub url: String,
    pub version: Option<String>,
    pub message: Option<String>,
}

struct ManagedChild {
    child: Child,
    stdin: Option<ChildStdin>,
    #[cfg(windows)]
    job: Option<WinJobObject>,
    stderr_tail: Arc<Mutex<VecDeque<u8>>>,
    stderr_drain: Option<JoinHandle<()>>,
}

enum BackendState {
    Idle,
    Starting,
    Attached {
        version: String,
    },
    Managed {
        proc: ManagedChild,
        version: String,
        desktop_link_token: Option<String>,
    },
    Stopping,
    Failed {
        message: String,
    },
    Stopped,
}

pub struct BackendManager {
    host: String,
    port: u16,
    state: Mutex<BackendState>,
}

impl BackendManager {
    pub fn new(host: &str, port: u16) -> Self {
        Self {
            host: host.to_owned(),
            port,
            state: Mutex::new(BackendState::Idle),
        }
    }

    pub fn base_url(&self) -> String {
        format!("http://{}:{}", self.host, self.port)
    }

    pub fn desktop_link_token(&self) -> Option<String> {
        let guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        match &*guard {
            BackendState::Managed {
                desktop_link_token, ..
            } => desktop_link_token.clone(),
            _ => None,
        }
    }

    pub fn status_snapshot(&self) -> BackendStatusSnapshot {
        let url = self.base_url();
        let guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        match &*guard {
            BackendState::Idle | BackendState::Starting => BackendStatusSnapshot {
                mode: "starting".to_owned(),
                url,
                version: None,
                message: None,
            },
            BackendState::Attached { version } => BackendStatusSnapshot {
                mode: "attached".to_owned(),
                url,
                version: Some(version.clone()),
                message: None,
            },
            BackendState::Managed { version, .. } => BackendStatusSnapshot {
                mode: "managed".to_owned(),
                url,
                version: Some(version.clone()),
                message: None,
            },
            BackendState::Stopping => BackendStatusSnapshot {
                mode: "stopping".to_owned(),
                url,
                version: None,
                message: None,
            },
            BackendState::Failed { message } => BackendStatusSnapshot {
                mode: "error".to_owned(),
                url,
                version: None,
                message: Some(message.clone()),
            },
            BackendState::Stopped => BackendStatusSnapshot {
                mode: "stopped".to_owned(),
                url,
                version: None,
                message: None,
            },
        }
    }

    /// Probes for an existing FOOTBALL AI backend on loopback; attaches if healthy, rejects
    /// foreign listeners, or spawns and supervises a managed backend from `backend/.venv`.
    pub fn start_or_attach(&self) -> Result<BackendStatusSnapshot, String> {
        {
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            match *guard {
                BackendState::Idle | BackendState::Failed { .. } => {
                    *guard = BackendState::Starting;
                }
                BackendState::Attached { .. } | BackendState::Managed { .. } => {
                    drop(guard);
                    return Ok(self.status_snapshot());
                }
                BackendState::Starting | BackendState::Stopping | BackendState::Stopped => {
                    return Err(
                        "Backend lifecycle is already starting or shutting down.".to_owned()
                    );
                }
            }
        }

        match probe_health(&self.host, self.port, HEALTH_PROBE_TIMEOUT) {
            HealthProbeResult::HealthyFootballAi { version } => {
                self.commit_attached(version)?;
                return Ok(self.status_snapshot());
            }
            HealthProbeResult::ForeignService { reason } => {
                let msg = format!(
                    "Port {}:{} is occupied by a non-FOOTBALL AI service ({reason}). \
                     Close that process or free port {} and relaunch.",
                    self.host, self.port, self.port
                );
                self.set_failed_if_starting(msg.clone());
                return Err(msg);
            }
            HealthProbeResult::Unreachable => {}
        }

        let paths = self.locate_backend()?;
        let desktop_link_token = generate_desktop_link_token();
        let managed = match spawn_managed_backend(
            &paths,
            &self.host,
            self.port,
            desktop_link_token.as_deref(),
        ) {
            Ok(m) => m,
            Err(err) => {
                self.set_failed_if_starting(err.clone());
                return Err(err);
            }
        };

        self.wait_for_managed_startup(managed, desktop_link_token)
    }

    fn locate_backend(&self) -> Result<BackendPaths, String> {
        let backend_dir = locate_backend_dir().inspect_err(|err| {
            self.set_failed_if_starting(err.clone());
        })?;
        validate_backend_dir(&backend_dir).inspect_err(|err| {
            self.set_failed_if_starting(err.clone());
        })
    }

    fn wait_for_managed_startup(
        &self,
        mut managed: ManagedChild,
        desktop_link_token: Option<String>,
    ) -> Result<BackendStatusSnapshot, String> {
        let deadline = Instant::now() + STARTUP_WAIT_TIMEOUT;
        while Instant::now() < deadline {
            if !self.is_starting() {
                terminate_managed_child(&mut managed);
                return Err("Backend startup aborted due to application shutdown.".to_owned());
            }

            if let Ok(Some(exit_status)) = managed.child.try_wait() {
                terminate_managed_child(&mut managed);
                let tail = read_stderr_tail(&managed.stderr_tail);
                let msg = format_startup_failure(
                    &format!("Managed FastAPI backend exited prematurely ({exit_status})"),
                    &tail,
                );
                self.set_failed_if_starting(msg.clone());
                return Err(msg);
            }

            if let HealthProbeResult::HealthyFootballAi { version } =
                probe_health(&self.host, self.port, HEALTH_PROBE_TIMEOUT)
            {
                return self.commit_managed(managed, version, desktop_link_token);
            }

            thread::sleep(STARTUP_POLL_INTERVAL);
        }

        terminate_managed_child(&mut managed);
        let tail = read_stderr_tail(&managed.stderr_tail);
        let msg = format_startup_failure(
            &format!(
                "Timed out after {}s waiting for managed FastAPI backend on {}:{}",
                STARTUP_WAIT_TIMEOUT.as_secs(),
                self.host,
                self.port
            ),
            &tail,
        );
        self.set_failed_if_starting(msg.clone());
        Err(msg)
    }

    fn is_starting(&self) -> bool {
        let guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        matches!(*guard, BackendState::Starting)
    }

    fn commit_attached(&self, version: String) -> Result<(), String> {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if !matches!(*guard, BackendState::Starting) {
            return Err("Backend startup aborted due to application shutdown.".to_owned());
        }
        *guard = BackendState::Attached { version };
        Ok(())
    }

    fn commit_managed(
        &self,
        mut managed: ManagedChild,
        version: String,
        desktop_link_token: Option<String>,
    ) -> Result<BackendStatusSnapshot, String> {
        {
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            if !matches!(*guard, BackendState::Starting) {
                drop(guard);
                terminate_managed_child(&mut managed);
                return Err("Backend startup aborted due to application shutdown.".to_owned());
            }
            *guard = BackendState::Managed {
                proc: managed,
                version,
                desktop_link_token,
            };
        }
        Ok(self.status_snapshot())
    }

    /// Stops a managed FastAPI backend temporarily (e.g., to release locked DLLs like `cv2.pyd`
    /// during pip installs) and resets state to `Idle` so `start_or_attach()` can restart it.
    /// Returns `true` if a managed backend was stopped; leaves attached/external backends untouched.
    pub fn stop_managed_for_maintenance(&self) -> bool {
        let managed = {
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            if !matches!(*guard, BackendState::Managed { .. }) {
                return false;
            }
            let prev = std::mem::replace(&mut *guard, BackendState::Stopping);
            match prev {
                BackendState::Managed { proc, .. } => Some(proc),
                _ => None,
            }
        };

        if let Some(mut proc) = managed {
            terminate_managed_child(&mut proc);
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            *guard = BackendState::Idle;
            return true;
        }
        false
    }

    /// Gracefully stops the managed FastAPI backend (if owned); leaves attached backends and
    /// external Ollama completely untouched. Idempotent.
    pub fn shutdown(&self) {
        let managed = {
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            let prev = std::mem::replace(&mut *guard, BackendState::Stopping);
            match prev {
                BackendState::Managed { proc, .. } => Some(proc),
                _ => {
                    *guard = BackendState::Stopped;
                    None
                }
            }
        };

        if let Some(mut proc) = managed {
            terminate_managed_child(&mut proc);
            let mut guard = self
                .state
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            *guard = BackendState::Stopped;
        }
    }

    fn set_failed_if_starting(&self, message: String) {
        let mut guard = self
            .state
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if matches!(*guard, BackendState::Starting) {
            *guard = BackendState::Failed { message };
        }
    }
}

impl Drop for BackendManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn format_startup_failure(prefix: &str, tail: &str) -> String {
    if tail.is_empty() {
        format!("{prefix}.")
    } else {
        format!("{prefix}: {tail}")
    }
}

fn terminate_managed_child(managed: &mut ManagedChild) {
    // 1. Signal graceful Uvicorn shutdown via stdin directive + EOF so FastAPI lifespan runs.
    if let Some(mut stdin) = managed.stdin.take() {
        let _ = stdin.write_all(b"shutdown\n");
        let _ = stdin.flush();
        drop(stdin);
    }

    let deadline = Instant::now() + GRACEFUL_SHUTDOWN_TIMEOUT;
    let mut exited = false;
    while Instant::now() < deadline {
        match managed.child.try_wait() {
            Ok(Some(_)) => {
                exited = true;
                break;
            }
            Ok(None) => thread::sleep(Duration::from_millis(50)),
            Err(_) => break,
        }
    }

    // 2. Fallback: hard-terminate the entire process tree (including any CUDA CV worker).
    if !exited {
        #[cfg(windows)]
        if let Some(job) = managed.job.as_ref() {
            let _ = job.terminate(1);
        }
        let _ = managed.child.kill();
        let _ = managed.child.wait();
    }

    // 3. Always drop the Win32 Job Object handle so the kernel reaps any lingering grandchildren.
    #[cfg(windows)]
    {
        managed.job.take();
    }

    // 4. Join the stderr drain thread now that all writers are terminated so stderr_tail is complete.
    if let Some(handle) = managed.stderr_drain.take() {
        let _ = handle.join();
    }
}

fn generate_desktop_link_token() -> Option<String> {
    let mut bytes = [0u8; 32];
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
            return None;
        }
    }
    #[cfg(not(windows))]
    {
        let mut f = std::fs::File::open("/dev/urandom").ok()?;
        f.read_exact(&mut bytes).ok()?;
    }
    let mut hex = String::with_capacity(64);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut hex, "{b:02x}");
    }
    Some(hex)
}

fn spawn_managed_backend(
    paths: &BackendPaths,
    host: &str,
    port: u16,
    desktop_link_token: Option<&str>,
) -> Result<ManagedChild, String> {
    #[cfg(windows)]
    let job = WinJobObject::new_kill_on_close()
        .map_err(|e| format!("Failed to create Windows Job Object for backend supervision: {e}"))?;

    let mut cmd = Command::new(&paths.venv_python);
    cmd.args([
        "-E",
        "-s",
        "-m",
        "app.desktop_runner",
        "--host",
        host,
        "--port",
        &port.to_string(),
    ])
    .current_dir(&paths.backend_dir)
    .env_remove("PYTHONPATH")
    .env_remove("PYTHONHOME")
    .env_remove("PYTHONSTARTUP")
    .env_remove("PYTHONUSERBASE")
    .stdin(Stdio::piped())
    .stdout(Stdio::null())
    .stderr(Stdio::piped());

    if let Some(tok) = desktop_link_token {
        cmd.env("FAI_DESKTOP_LINK_TOKEN", tok);
    } else {
        cmd.env_remove("FAI_DESKTOP_LINK_TOKEN");
    }

    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("Failed to launch backend virtual environment Python process: {e}"))?;

    #[cfg(windows)]
    if let Err(err) = job.assign_process(child.as_handle()) {
        let _ = child.kill();
        let _ = child.wait();
        return Err(format!(
            "Failed to assign backend process to Windows Job Object: {err}"
        ));
    }

    let stdin = child.stdin.take();
    let stderr_tail = Arc::new(Mutex::new(VecDeque::with_capacity(MAX_STDERR_TAIL_BYTES)));
    let stderr_drain = if let Some(stderr) = child.stderr.take() {
        let sink = Arc::clone(&stderr_tail);
        match thread::Builder::new()
            .name("fai-backend-stderr-drain".to_owned())
            .spawn(move || drain_stderr_ring(stderr, &sink))
        {
            Ok(handle) => Some(handle),
            Err(err) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(format!(
                    "Failed to start backend stderr drain thread: {err}"
                ));
            }
        }
    } else {
        None
    };

    Ok(ManagedChild {
        child,
        stdin,
        #[cfg(windows)]
        job: Some(job),
        stderr_tail,
        stderr_drain,
    })
}

fn drain_stderr_ring<R: Read>(mut reader: R, sink: &Mutex<VecDeque<u8>>) {
    let mut buf = [0u8; 2048];
    while let Ok(n) = reader.read(&mut buf) {
        if n == 0 {
            break;
        }
        if let Ok(mut guard) = sink.lock() {
            for &byte in &buf[..n] {
                if guard.len() >= MAX_STDERR_TAIL_BYTES {
                    guard.pop_front();
                }
                guard.push_back(byte);
            }
        }
    }
}

fn sanitize_single_line(raw: &str, max_chars: usize) -> String {
    raw.chars()
        .map(|c| if c.is_control() { ' ' } else { c })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .chars()
        .take(max_chars)
        .collect()
}

fn read_stderr_tail(sink: &Mutex<VecDeque<u8>>) -> String {
    let bytes: Vec<u8> = match sink.lock() {
        Ok(guard) => guard.iter().copied().collect(),
        Err(_) => return String::new(),
    };
    let text = String::from_utf8_lossy(&bytes);
    text.lines()
        .rev()
        .find(|line| !line.trim().is_empty())
        .map(|line| sanitize_single_line(line, 240))
        .unwrap_or_default()
}

fn is_cargo_target_profile_dir(dir: &Path) -> bool {
    let profile_ok = dir
        .file_name()
        .and_then(|n| n.to_str())
        .is_some_and(|n| matches!(n, "debug" | "release"));
    let parent_is_target = dir
        .parent()
        .and_then(Path::file_name)
        .and_then(|n| n.to_str())
        .is_some_and(|n| n == "target");
    let grandparent_is_tauri = dir
        .parent()
        .and_then(Path::parent)
        .and_then(Path::file_name)
        .and_then(|n| n.to_str())
        .is_some_and(|n| n == "src-tauri");
    profile_ok && parent_is_target && grandparent_is_tauri
}

/// Builds trusted search candidates anchored strictly to the executable directory (never `cwd`).
/// Ancestor walking is limited to Cargo `target/{debug,release}` builds and debug builds only.
pub fn trusted_search_anchors(exe_dir: Option<&Path>) -> Vec<PathBuf> {
    let mut candidates = Vec::new();
    if let Some(dir) = exe_dir {
        // Installed layout: `backend/` bundled next to the desktop executable.
        candidates.push(dir.join("backend"));

        // Local workspace build layout: `<repo>/frontend/src-tauri/target/{debug,release}/app.exe`.
        if is_cargo_target_profile_dir(dir) {
            if let Some(repo_root) = dir.ancestors().nth(4) {
                candidates.push(repo_root.join("backend"));
            }
        }
    }

    #[cfg(debug_assertions)]
    {
        if let Some(repo_root) = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().nth(2) {
            candidates.push(repo_root.join("backend"));
        }
    }

    candidates
}

#[cfg(windows)]
pub(crate) fn strip_windows_verbatim_prefix(path: PathBuf) -> PathBuf {
    if let Some(s) = path.to_str() {
        if let Some(rest) = s.strip_prefix(r"\\?\") {
            if !rest.starts_with("UNC\\") {
                return PathBuf::from(rest);
            }
        }
    }
    path
}

#[cfg(not(windows))]
pub(crate) fn strip_windows_verbatim_prefix(path: PathBuf) -> PathBuf {
    path
}

/// Locates the `backend/` source directory containing `app/desktop_runner.py` (even if `.venv`
/// has not been created yet). Release builds never honor `FAI_BACKEND_DIR`.
pub fn locate_backend_dir() -> Result<PathBuf, String> {
    #[cfg(debug_assertions)]
    let env_override = env::var_os("FAI_BACKEND_DIR").map(PathBuf::from);
    #[cfg(not(debug_assertions))]
    let env_override: Option<PathBuf> = None;

    let exe_dir = env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(Path::to_path_buf));
    let anchors = trusted_search_anchors(exe_dir.as_deref());
    find_backend_dir(env_override.as_deref(), &anchors)
}

fn is_not_symlink(path: &Path) -> bool {
    std::fs::symlink_metadata(path)
        .map(|meta| !meta.file_type().is_symlink())
        .unwrap_or(false)
}

/// Finds `backend/` containing `app/desktop_runner.py` without requiring `backend/.venv`.
/// Explicit `override_dir` fails immediately when invalid.
pub fn find_backend_dir(
    override_dir: Option<&Path>,
    candidates: &[PathBuf],
) -> Result<PathBuf, String> {
    if let Some(dir) = override_dir {
        let runner = dir.join("app").join("desktop_runner.py");
        if !runner.is_file() || !is_not_symlink(dir) || !is_not_symlink(&runner) {
            return Err(format!(
                "Backend directory '{}' does not contain a regular app/desktop_runner.py.",
                dir.display()
            ));
        }
        let canon = dir
            .canonicalize()
            .map_err(|e| format!("Failed to canonicalize backend directory: {e}"))?;
        return Ok(strip_windows_verbatim_prefix(canon));
    }

    for candidate in candidates {
        let runner = candidate.join("app").join("desktop_runner.py");
        if !runner.is_file() || !is_not_symlink(candidate) || !is_not_symlink(&runner) {
            continue;
        }
        let canon = candidate
            .canonicalize()
            .map_err(|e| format!("Failed to canonicalize backend directory: {e}"))?;
        return Ok(strip_windows_verbatim_prefix(canon));
    }

    Err(
        "Could not locate FOOTBALL AI backend directory containing app/desktop_runner.py. \
         Ensure the extracted backend/ folder sits next to FOOTBALL AI.exe."
            .to_owned(),
    )
}

/// Derives the portable application root directory (`backend_dir.parent()`), matching
/// `REPO_ROOT = Path(__file__).resolve().parents[2]` in `backend/app/config.py`.
pub fn resolve_app_root(backend_dir: &Path) -> PathBuf {
    backend_dir.parent().unwrap_or(backend_dir).to_path_buf()
}

pub(crate) fn validate_backend_dir(candidate: &Path) -> Result<BackendPaths, String> {
    let runner = candidate.join("app").join("desktop_runner.py");
    if !runner.is_file() || !is_not_symlink(candidate) || !is_not_symlink(&runner) {
        return Err(format!(
            "Backend directory '{}' does not contain a regular app/desktop_runner.py.",
            candidate.display()
        ));
    }
    let venv_dir = candidate.join(".venv");
    let pyvenv_cfg = venv_dir.join("pyvenv.cfg");
    let venv_python = venv_python_path(candidate);
    if !pyvenv_cfg.is_file() || !venv_python.is_file() || !is_not_symlink(&venv_dir) {
        return Err(
            "Backend virtual environment (backend/.venv with pyvenv.cfg and Python 3.13) is \
             missing. Global Python is not allowed (D-001)."
                .to_owned(),
        );
    }

    let canon_backend = candidate
        .canonicalize()
        .map_err(|e| format!("Failed to canonicalize backend directory: {e}"))?;
    let canon_venv = venv_dir
        .canonicalize()
        .map_err(|e| format!("Failed to canonicalize backend .venv: {e}"))?;
    if !canon_venv.starts_with(&canon_backend) {
        return Err("Refused backend .venv resolving outside backend/.".to_owned());
    }
    let canon_python = venv_python
        .canonicalize()
        .map_err(|e| format!("Failed to canonicalize backend venv Python: {e}"))?;
    if !canon_python.starts_with(&canon_venv) {
        return Err("Refused backend venv Python resolving outside backend/.venv.".to_owned());
    }

    Ok(BackendPaths {
        backend_dir: strip_windows_verbatim_prefix(canon_backend),
        venv_python: strip_windows_verbatim_prefix(canon_python),
    })
}

/// Resolves `backend/` and its required project virtual environment (`backend/.venv`).
/// Explicit `override_dir` fails immediately when invalid; global Python is never used (`D-001`).
#[cfg_attr(not(test), allow(dead_code))]
pub fn resolve_backend_paths(
    override_dir: Option<&Path>,
    candidates: &[PathBuf],
) -> Result<BackendPaths, String> {
    let backend_dir = find_backend_dir(override_dir, candidates)?;
    validate_backend_dir(&backend_dir)
}

pub(crate) fn venv_python_path(backend_dir: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        backend_dir.join(".venv").join("Scripts").join("python.exe")
    }
    #[cfg(not(windows))]
    {
        backend_dir.join(".venv").join("bin").join("python")
    }
}

fn format_host_header(host: &str, port: u16) -> String {
    if host.contains(':') && !host.starts_with('[') {
        format!("[{host}]:{port}")
    } else {
        format!("{host}:{port}")
    }
}

/// Probes `GET /health` over raw loopback TCP with a strict total deadline (never uses proxy env).
pub fn probe_health(host: &str, port: u16, timeout: Duration) -> HealthProbeResult {
    let ip: IpAddr = match host {
        "localhost" | "127.0.0.1" => IpAddr::V4(Ipv4Addr::LOCALHOST),
        other => match other.parse() {
            Ok(addr) => addr,
            Err(_) => return HealthProbeResult::Unreachable,
        },
    };
    let addr = SocketAddr::new(ip, port);
    let deadline = Instant::now() + timeout;

    let mut stream = match TcpStream::connect_timeout(&addr, timeout) {
        Ok(s) => s,
        Err(_) => return HealthProbeResult::Unreachable,
    };

    let remaining = deadline.saturating_duration_since(Instant::now());
    if remaining.is_zero() {
        return HealthProbeResult::ForeignService {
            reason: "timed out before writing /health probe".to_owned(),
        };
    }
    let _ = stream.set_write_timeout(Some(remaining));

    let host_hdr = format_host_header(host, port);
    // HTTP/1.0 prevents chunked transfer encoding on the /health response body.
    let req = format!(
        "GET /health HTTP/1.0\r\nHost: {host_hdr}\r\nAccept: application/json\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return HealthProbeResult::ForeignService {
            reason: "failed to write /health probe".to_owned(),
        };
    }

    let mut raw = Vec::new();
    let mut chunk = [0u8; 1024];
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return HealthProbeResult::ForeignService {
                reason: "timed out reading /health response".to_owned(),
            };
        }
        let _ = stream.set_read_timeout(Some(remaining));

        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                let cap_left = MAX_HEALTH_RESPONSE_BYTES.saturating_sub(raw.len());
                raw.extend_from_slice(&chunk[..n.min(cap_left)]);
                if raw.len() >= MAX_HEALTH_RESPONSE_BYTES {
                    break;
                }
            }
            Err(err) if err.kind() == ErrorKind::Interrupted => continue,
            Err(_) => {
                return HealthProbeResult::ForeignService {
                    reason: "read error on /health probe".to_owned(),
                };
            }
        }
    }

    parse_health_http_response(&raw)
}

fn split_http_head_body(text: &str) -> Option<(&str, &str)> {
    let crlf_idx = text.find("\r\n\r\n");
    let lf_idx = text.find("\n\n");
    match (crlf_idx, lf_idx) {
        (Some(c), Some(l)) if c <= l => Some((&text[..c], &text[c + 4..])),
        (Some(_), Some(l)) => Some((&text[..l], &text[l + 2..])),
        (Some(c), None) => Some((&text[..c], &text[c + 4..])),
        (None, Some(l)) => Some((&text[..l], &text[l + 2..])),
        (None, None) => None,
    }
}

/// Validates that an HTTP response came from FOOTBALL AI's `/health` endpoint.
pub fn parse_health_http_response(raw: &[u8]) -> HealthProbeResult {
    let text = String::from_utf8_lossy(raw);
    let (head, body) = match split_http_head_body(&text) {
        Some(parts) => parts,
        None => {
            return HealthProbeResult::ForeignService {
                reason: "non-HTTP response on port".to_owned(),
            }
        }
    };

    let mut lines = head.lines();
    let status_line = lines.next().unwrap_or_default().trim();
    let mut parts = status_line.split_ascii_whitespace();
    let proto = parts.next().unwrap_or_default();
    let code = parts.next().unwrap_or_default();
    if !matches!(proto, "HTTP/1.0" | "HTTP/1.1") || code != "200" {
        return HealthProbeResult::ForeignService {
            reason: format!(
                "unexpected status '{}'",
                sanitize_single_line(status_line, MAX_STATUS_LINE_CHARS)
            ),
        };
    }

    let has_corp_same_origin = lines.any(|line| {
        line.split_once(':').is_some_and(|(k, v)| {
            k.trim()
                .eq_ignore_ascii_case("cross-origin-resource-policy")
                && v.trim().eq_ignore_ascii_case("same-origin")
        })
    });
    if !has_corp_same_origin {
        return HealthProbeResult::ForeignService {
            reason: "missing FOOTBALL AI Cross-Origin-Resource-Policy header".to_owned(),
        };
    }

    let parsed: serde_json::Value = match serde_json::from_str(body.trim()) {
        Ok(v) => v,
        Err(_) => {
            return HealthProbeResult::ForeignService {
                reason: "non-JSON /health response".to_owned(),
            }
        }
    };
    let status_ok = parsed.get("status").and_then(|v| v.as_str()) == Some("ok");
    let version = parsed
        .get("version")
        .and_then(|v| v.as_str())
        .map(|v| sanitize_single_line(v, MAX_VERSION_CHARS))
        .filter(|v| !v.is_empty());

    match (status_ok, version) {
        (true, Some(ver)) => HealthProbeResult::HealthyFootballAi { version: ver },
        _ => HealthProbeResult::ForeignService {
            reason: "JSON /health body does not match FOOTBALL AI schema".to_owned(),
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;

    #[test]
    fn parses_valid_football_ai_health_and_rejects_foreign_or_smuggled_responses() {
        let valid = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nCross-Origin-Resource-Policy: same-origin\r\n\r\n{\"status\":\"ok\",\"version\":\"0.5.0\"}";
        assert_eq!(
            parse_health_http_response(valid),
            HealthProbeResult::HealthyFootballAi {
                version: "0.5.0".to_owned()
            }
        );

        let fake_code = b"HTTP/1.1 2001 Weird\r\nCross-Origin-Resource-Policy: same-origin\r\n\r\n{\"status\":\"ok\",\"version\":\"1.0\"}";
        assert!(matches!(
            parse_health_http_response(fake_code),
            HealthProbeResult::ForeignService { .. }
        ));

        let lf_smuggle = b"HTTP/1.1 200 OK\nContent-Type: text/plain\n\nCross-Origin-Resource-Policy: same-origin\r\n\r\n{\"status\":\"ok\",\"version\":\"1.0\"}";
        assert!(matches!(
            parse_health_http_response(lf_smuggle),
            HealthProbeResult::ForeignService { .. }
        ));

        let foreign_no_corp =
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n\r\n{\"status\":\"ok\",\"version\":\"1.0\"}";
        assert!(matches!(
            parse_health_http_response(foreign_no_corp),
            HealthProbeResult::ForeignService { .. }
        ));
    }

    #[test]
    fn manager_attaches_to_healthy_listener_and_leaves_it_untouched_on_shutdown() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind ephemeral port");
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 512];
                let _ = stream.read(&mut req);
                let resp = "HTTP/1.0 200 OK\r\nContent-Type: application/json\r\nCross-Origin-Resource-Policy: same-origin\r\nConnection: close\r\n\r\n{\"status\":\"ok\",\"version\":\"0.5.0\"}";
                let _ = stream.write_all(resp.as_bytes());
            }
        });

        let mgr = BackendManager::new("127.0.0.1", port);
        let snap = mgr.start_or_attach().expect("should attach");
        server.join().unwrap();

        assert_eq!(snap.mode, "attached");
        assert_eq!(snap.version.as_deref(), Some("0.5.0"));
        mgr.shutdown();
        mgr.shutdown(); // idempotent
        assert_eq!(mgr.status_snapshot().mode, "stopped");
    }

    #[test]
    fn manager_rejects_foreign_listener_without_spawning() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("bind ephemeral port");
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 512];
                let _ = stream.read(&mut req);
                let resp = "HTTP/1.0 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n<html>other</html>";
                let _ = stream.write_all(resp.as_bytes());
            }
        });

        let mgr = BackendManager::new("127.0.0.1", port);
        let err = mgr.start_or_attach().expect_err("must reject foreign port");
        server.join().unwrap();
        assert!(err.contains("non-FOOTBALL AI"));
        assert_eq!(mgr.status_snapshot().mode, "error");
    }

    #[test]
    fn resolves_project_venv_and_fails_immediately_on_invalid_override() {
        let manifest = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let fake_exe_dir = manifest.join("target").join("release");
        let anchors = trusted_search_anchors(Some(&fake_exe_dir));
        let resolved =
            resolve_backend_paths(None, &anchors).expect("should resolve repo backend venv");
        assert!(resolved.backend_dir.join("app/desktop_runner.py").is_file());
        assert!(resolved.venv_python.is_file());
        assert!(resolved.venv_python.to_string_lossy().contains(".venv"));

        // Invalid explicit override must fail instead of falling through to anchors.
        let invalid = resolve_backend_paths(Some(Path::new("C:\\nonexistent_fai_dir")), &anchors);
        assert!(invalid.is_err());

        // Non-target exe_dir (e.g. Downloads) must NOT walk ancestors.
        let downloads = Path::new("C:\\Users\\demo\\Downloads");
        let rel_anchors = trusted_search_anchors(Some(downloads));
        assert_eq!(rel_anchors[0], downloads.join("backend"));
    }

    #[test]
    fn finds_backend_dir_without_venv_and_resolves_app_root() {
        let unique = std::env::temp_dir().join(format!(
            "fai_backend_dir_test_{}_{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        let backend_dir = unique.join("backend");
        std::fs::create_dir_all(backend_dir.join("app")).unwrap();
        std::fs::write(
            backend_dir.join("app").join("desktop_runner.py"),
            "# runner\n",
        )
        .unwrap();

        let anchors = vec![backend_dir.clone()];
        let found = find_backend_dir(None, &anchors).expect("must locate backend without .venv");
        assert_eq!(resolve_app_root(&found), found.parent().unwrap());
        assert!(validate_backend_dir(&found).is_err());

        let _ = std::fs::remove_dir_all(&unique);
    }

    #[test]
    fn stop_managed_for_maintenance_is_noop_when_idle_and_keeps_idle_state() {
        let mgr = BackendManager::new("127.0.0.1", 8000);
        assert_eq!(mgr.status_snapshot().mode, "starting");
        assert!(!mgr.stop_managed_for_maintenance());
        assert_eq!(mgr.status_snapshot().mode, "starting");
    }
}
