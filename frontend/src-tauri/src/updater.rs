//! Pure-Rust staged portable-ZIP self-updater for FOOTBALL AI (Windows Tauri v2).
//!
//! Security invariants:
//! - Zero `tauri-plugin-shell`, zero `tauri-plugin-fs`, zero `tauri-plugin-http`.
//!   `cmd.exe` / `powershell.exe` are never invoked.
//! - Manual trigger only (never runs in background on startup).
//! - Strict HTTPS allowlist: `https://github.com/mtv287/Football-AI/releases/download/<tag>/<asset>`
//!   with matching tag across ZIP and `SHA256SUMS.txt`, strict SemVer upgrade-only check, and
//!   at most one redirect strictly to GitHub's official release CDN hosts.
//! - Fail-closed SHA-256 verification against both downloaded `SHA256SUMS.txt` and the
//!   archive's internal `SHA256SUMS.txt` (bidirectional exact file-set equality + size cap).
//! - Safe extraction rejecting Zip-Slip, symlinks/junctions (`FILE_ATTRIBUTE_REPARSE_POINT`),
//!   file-count/size bombs, duplicate entries, Windows reserved device names, and any path
//!   touching protected user state (`data/`, `uploads/`, `models/`, `backend/.env`, `backend/.venv/`).
//! - Refuses in-place overwrite inside debug builds or `.git/` development checkouts (in both
//!   normal mode and `--apply-update` mode).
//! - Re-verifies `extracted/` against `SHA256SUMS.txt` and allowlist immediately before swapping
//!   (closing TOCTOU windows), waits strictly for parent exit, and rolls back on failure.

use std::collections::HashSet;
use std::env;
use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use reqwest::blocking::Client;
use reqwest::header::{ACCEPT_ENCODING, LOCATION, USER_AGENT};
use reqwest::redirect::Policy;
use reqwest::StatusCode;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Emitter};
use url::Url;
use zip::ZipArchive;

#[cfg(windows)]
use std::os::windows::fs::MetadataExt;
#[cfg(windows)]
use std::os::windows::process::CommandExt;

use crate::backend::{
    locate_backend_dir, resolve_app_root, strip_windows_verbatim_prefix, BackendManager,
};
use crate::runtimes::RuntimeManager;

pub const UPDATE_PROGRESS_EVENT: &str = "update:progress";
pub const EXPECTED_REPO: &str = "mtv287/Football-AI";
pub const PORTABLE_ZIP_NAME: &str = "FootballAI-win64x.zip";
pub const CHECKSUMS_FILE_NAME: &str = "SHA256SUMS.txt";
pub const TARGET_EXE_NAME: &str = "FOOTBALL AI.exe";

const MAX_RELEASE_URL_LEN: usize = 512;
const MAX_REDIRECT_URL_LEN: usize = 4096;
const MAX_CHECKSUMS_BYTES: u64 = 64 * 1024;
const MAX_ZIP_BYTES: u64 = 200 * 1024 * 1024;
const MAX_EXTRACTED_FILES: usize = 500;
const MAX_EXTRACTED_BYTES: u64 = 250 * 1024 * 1024;
const DOWNLOAD_TIMEOUT: Duration = Duration::from_secs(180);
const CONNECT_TIMEOUT: Duration = Duration::from_secs(15);
const PROGRESS_EMIT_INTERVAL: Duration = Duration::from_millis(150);
const PARENT_EXIT_TIMEOUT_MS: u32 = 15_000;
const STALE_STAGING_AGE: Duration = Duration::from_secs(3600);
const STAGING_SUBDIR: &str = "FOOTBALL AI";
const STAGING_LEAF: &str = "update-staging";
const UPDATER_HELPER_EXE: &str = "football-ai-updater.exe";

const ALLOWED_REDIRECT_HOSTS: &[&str] = &[
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
];
const FORBIDDEN_BACKEND_APP_EXTS: &[&str] = &[
    "db",
    "db-wal",
    "db-shm",
    "db-journal",
    "sqlite",
    "sqlite3",
    "dll",
    "pyd",
    "exe",
    "so",
    "pt",
    "pth",
    "ckpt",
    "safetensors",
    "gguf",
    "key",
    "pem",
    "pfx",
    "p12",
    "crt",
    "bat",
    "cmd",
    "ps1",
    "vbs",
];
const WINDOWS_RESERVED_STEMS: &[&str] = &[
    "con", "prn", "aux", "nul", "com1", "com2", "com3", "com4", "com5", "com6", "com7", "com8",
    "com9", "lpt1", "lpt2", "lpt3", "lpt4", "lpt5", "lpt6", "lpt7", "lpt8", "lpt9",
];

#[cfg(windows)]
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;
#[cfg(windows)]
const CREATE_NEW_PROCESS_GROUP: u32 = 0x0000_0200;
#[cfg(windows)]
const DETACHED_PROCESS: u32 = 0x0000_0008;

#[derive(Debug, Clone, Deserialize)]
pub struct ApplyUpdateRequest {
    pub asset_url: String,
    pub checksums_url: String,
    pub target_version: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct UpdateProgressEvent {
    pub stage: String,
    pub percent: Option<u8>,
    pub bytes_downloaded: u64,
    pub total_bytes: Option<u64>,
    pub message: String,
    pub done: bool,
    pub ok: Option<bool>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
struct UpdateManifest {
    parent_pid: u32,
    app_root: String,
    staging_dir: String,
    target_exe_name: String,
    target_version: String,
}

pub struct UpdateManager {
    in_progress: Mutex<bool>,
}

impl UpdateManager {
    pub fn new() -> Self {
        Self {
            in_progress: Mutex::new(false),
        }
    }

    fn try_begin(&self) -> Result<(), String> {
        let mut guard = self
            .in_progress
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if *guard {
            return Err("An update is already in progress.".to_owned());
        }
        *guard = true;
        Ok(())
    }

    fn finish(&self) {
        let mut guard = self
            .in_progress
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        *guard = false;
    }
}

struct UpdateFlightGuard<'a> {
    manager: &'a UpdateManager,
}

impl Default for UpdateManager {
    fn default() -> Self {
        Self::new()
    }
}

impl Drop for UpdateFlightGuard<'_> {
    fn drop(&mut self) {
        self.manager.finish();
    }
}

#[allow(clippy::too_many_arguments)]
fn emit_progress(
    app: &AppHandle,
    stage: &str,
    percent: Option<u8>,
    bytes_downloaded: u64,
    total_bytes: Option<u64>,
    message: &str,
    done: bool,
    ok: Option<bool>,
) {
    let payload = UpdateProgressEvent {
        stage: stage.to_owned(),
        percent,
        bytes_downloaded,
        total_bytes,
        message: message.to_owned(),
        done,
        ok,
    };
    let _ = app.emit(UPDATE_PROGRESS_EVENT, payload);
}

fn is_safe_tag_segment(seg: &str) -> bool {
    !seg.is_empty()
        && seg.len() <= 128
        && seg != "."
        && seg != ".."
        && seg
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

fn parse_simple_semver(raw: &str) -> Option<(u64, u64, u64)> {
    let clean = raw
        .trim()
        .trim_start_matches(['v', 'V'])
        .split(['-', '+'])
        .next()?;
    let mut parts = clean.split('.');
    let major = parts.next()?.parse::<u64>().ok()?;
    let minor = parts.next()?.parse::<u64>().ok()?;
    let patch = parts.next()?.parse::<u64>().ok()?;
    if parts.next().is_some() {
        return None;
    }
    Some((major, minor, patch))
}

fn is_safe_version_label(ver: &str) -> bool {
    let trimmed = ver.trim();
    !trimmed.is_empty()
        && trimmed.len() <= 64
        && trimmed
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'+'))
        && parse_simple_semver(trimmed).is_some()
}

pub fn validate_github_release_asset_url(
    raw: &str,
    expected_filename: &str,
) -> Result<(Url, String), String> {
    if expected_filename != PORTABLE_ZIP_NAME && expected_filename != CHECKSUMS_FILE_NAME {
        return Err("Unexpected release asset filename.".to_owned());
    }
    if raw.is_empty()
        || raw.len() > MAX_RELEASE_URL_LEN
        || !raw.is_ascii()
        || raw
            .chars()
            .any(|c| c.is_control() || c.is_whitespace() || matches!(c, '\\' | '%' | '?' | '#'))
    {
        return Err("Release asset URL failed safety validation.".to_owned());
    }
    let parsed = Url::parse(raw).map_err(|_| "Release asset URL is malformed.".to_owned())?;
    if parsed.scheme() != "https" {
        return Err("Release asset URL must use HTTPS.".to_owned());
    }
    if parsed.host_str() != Some("github.com") {
        return Err("Release asset URL must point to github.com.".to_owned());
    }
    if !matches!(parsed.port(), None | Some(443)) {
        return Err("Release asset URL must use port 443.".to_owned());
    }
    if !parsed.username().is_empty() || parsed.password().is_some() {
        return Err("Release asset URL must not contain credentials.".to_owned());
    }
    if parsed.query().is_some() || parsed.fragment().is_some() {
        return Err("Release asset URL must not contain query or fragment parameters.".to_owned());
    }

    let prefix = format!("/{EXPECTED_REPO}/releases/download/");
    let suffix = format!("/{expected_filename}");
    let path = parsed.path();
    if !path.starts_with(&prefix) || !path.ends_with(&suffix) {
        return Err("Release asset URL does not match expected repository path.".to_owned());
    }
    let tag_part = &path[prefix.len()..path.len() - suffix.len()];
    if tag_part.contains('/') || !is_safe_tag_segment(tag_part) {
        return Err("Release asset URL contains an invalid tag segment.".to_owned());
    }
    let tag_owned = tag_part.to_owned();
    Ok((parsed, tag_owned))
}

pub fn validate_redirect_target(target: &Url) -> bool {
    if target.scheme() != "https" {
        return false;
    }
    if !target.username().is_empty() || target.password().is_some() {
        return false;
    }
    if !matches!(target.port(), None | Some(443)) {
        return false;
    }
    let Some(host) = target.host_str() else {
        return false;
    };
    let lower = host.to_ascii_lowercase();
    ALLOWED_REDIRECT_HOSTS.contains(&lower.as_str())
}

fn build_http_client() -> Result<Client, String> {
    Client::builder()
        .no_proxy()
        .https_only(true)
        .redirect(Policy::none())
        .connect_timeout(CONNECT_TIMEOUT)
        .timeout(DOWNLOAD_TIMEOUT)
        .build()
        .map_err(|e| format!("Failed to initialize HTTPS update client: {e}"))
}

fn fetch_with_single_github_redirect(
    client: &Client,
    url: &Url,
) -> Result<reqwest::blocking::Response, String> {
    let resp = client
        .get(url.clone())
        .header(ACCEPT_ENCODING, "identity")
        .header(
            USER_AGENT,
            format!("FOOTBALL-AI/{}", env!("CARGO_PKG_VERSION")),
        )
        .send()
        .map_err(|e| format!("Failed to reach GitHub Releases: {e}"))?;

    let status = resp.status();
    if matches!(
        status,
        StatusCode::MOVED_PERMANENTLY
            | StatusCode::FOUND
            | StatusCode::SEE_OTHER
            | StatusCode::TEMPORARY_REDIRECT
            | StatusCode::PERMANENT_REDIRECT
    ) {
        let loc_hdr = resp
            .headers()
            .get(LOCATION)
            .and_then(|v| v.to_str().ok())
            .ok_or_else(|| "GitHub redirect missing Location header.".to_owned())?;
        if loc_hdr.is_empty()
            || loc_hdr.len() > MAX_REDIRECT_URL_LEN
            || loc_hdr.chars().any(|c| c.is_control() || c.is_whitespace())
        {
            return Err("Blocked malformed redirect URL during update download.".to_owned());
        }
        let target = Url::parse(loc_hdr).map_err(|_| "GitHub redirect URL invalid.".to_owned())?;
        if !validate_redirect_target(&target) {
            return Err("Blocked unexpected redirect host during update download.".to_owned());
        }
        let redirected = client
            .get(target)
            .header(ACCEPT_ENCODING, "identity")
            .header(
                USER_AGENT,
                format!("FOOTBALL-AI/{}", env!("CARGO_PKG_VERSION")),
            )
            .send()
            .map_err(|e| format!("Failed to download release asset from CDN: {e}"))?;
        if !redirected.status().is_success() {
            return Err(format!(
                "Release asset CDN returned HTTP {}.",
                redirected.status().as_u16()
            ));
        }
        return Ok(redirected);
    }

    if !status.is_success() {
        return Err(format!(
            "GitHub Releases returned HTTP {}.",
            status.as_u16()
        ));
    }
    Ok(resp)
}

fn check_content_encoding_identity(resp: &reqwest::blocking::Response) -> Result<(), String> {
    if let Some(enc) = resp.headers().get(reqwest::header::CONTENT_ENCODING) {
        let val = enc.to_str().unwrap_or("").trim().to_ascii_lowercase();
        if !val.is_empty() && val != "identity" {
            return Err("Refused non-identity Content-Encoding on release download.".to_owned());
        }
    }
    Ok(())
}

fn download_bytes_capped(client: &Client, url: &Url, max_bytes: u64) -> Result<Vec<u8>, String> {
    let mut resp = fetch_with_single_github_redirect(client, url)?;
    check_content_encoding_identity(&resp)?;
    if let Some(cl) = resp.content_length() {
        if cl > max_bytes {
            return Err("Downloaded metadata exceeds safe size limit.".to_owned());
        }
    }
    let mut buf = Vec::new();
    let mut chunk = [0u8; 8192];
    loop {
        let n = resp
            .read(&mut chunk)
            .map_err(|e| format!("Failed reading checksums file: {e}"))?;
        if n == 0 {
            break;
        }
        if (buf.len() as u64).saturating_add(n as u64) > max_bytes {
            return Err("Downloaded metadata exceeds safe size limit.".to_owned());
        }
        buf.extend_from_slice(&chunk[..n]);
    }
    Ok(buf)
}

fn download_file_with_sha256<F>(
    client: &Client,
    url: &Url,
    dest_path: &Path,
    max_bytes: u64,
    mut on_progress: F,
) -> Result<(u64, String), String>
where
    F: FnMut(u64, Option<u64>, Option<u8>),
{
    let mut resp = fetch_with_single_github_redirect(client, url)?;
    check_content_encoding_identity(&resp)?;
    let total = resp.content_length();
    if let Some(cl) = total {
        if cl == 0 || cl > max_bytes {
            return Err("Release archive size is invalid or exceeds 200 MB limit.".to_owned());
        }
    }

    let mut file =
        File::create(dest_path).map_err(|e| format!("Failed creating staged archive: {e}"))?;
    let mut hasher = Sha256::new();
    let mut downloaded: u64 = 0;
    let mut last_emit = Instant::now();
    let mut last_pct: Option<u8> = None;
    let mut buf = [0u8; 64 * 1024];

    loop {
        let n = resp
            .read(&mut buf)
            .map_err(|e| format!("Download interrupted: {e}"))?;
        if n == 0 {
            break;
        }
        downloaded = downloaded.saturating_add(n as u64);
        if downloaded > max_bytes {
            return Err("Release archive exceeded 200 MB limit during download.".to_owned());
        }
        hasher.update(&buf[..n]);
        file.write_all(&buf[..n])
            .map_err(|e| format!("Failed writing staged archive: {e}"))?;

        let pct = total
            .filter(|t| *t > 0)
            .map(|t| ((downloaded.saturating_mul(100)) / t).min(100) as u8);
        if last_emit.elapsed() >= PROGRESS_EMIT_INTERVAL || pct != last_pct {
            last_emit = Instant::now();
            last_pct = pct;
            on_progress(downloaded, total, pct);
        }
    }
    file.flush()
        .map_err(|e| format!("Failed flushing staged archive: {e}"))?;
    if downloaded == 0 {
        return Err("Downloaded release archive is empty.".to_owned());
    }
    let hex_digest = format_hex_lower(&hasher.finalize());
    on_progress(downloaded, total, Some(100));
    Ok((downloaded, hex_digest))
}

fn format_hex_lower(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(out, "{b:02x}");
    }
    out
}

pub fn parse_sha256_for_file(checksums_text: &str, target_filename: &str) -> Option<String> {
    let normalized_target = target_filename.trim().replace('\\', "/");
    for raw_line in checksums_text.lines() {
        let line = raw_line.trim().trim_start_matches('\u{feff}');
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut parts = line.splitn(2, |c: char| c.is_ascii_whitespace());
        let hash_part = parts.next()?.trim();
        let rest = parts
            .next()?
            .trim()
            .trim_start_matches('*')
            .replace('\\', "/");
        if hash_part.len() != 64 || !hash_part.bytes().all(|b| b.is_ascii_hexdigit()) {
            continue;
        }
        if rest.eq_ignore_ascii_case(&normalized_target) {
            return Some(hash_part.to_ascii_lowercase());
        }
    }
    None
}

fn parse_all_checksums(checksums_text: &str) -> Result<Vec<(String, String)>, String> {
    let mut entries = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();
    for raw_line in checksums_text.lines() {
        let line = raw_line.trim().trim_start_matches('\u{feff}');
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let mut parts = line.splitn(2, |c: char| c.is_ascii_whitespace());
        let Some(hash_part) = parts.next().map(str::trim) else {
            return Err("Malformed line in internal SHA256SUMS.txt.".to_owned());
        };
        let Some(rel_part) = parts
            .next()
            .map(|s| s.trim().trim_start_matches('*').replace('\\', "/"))
        else {
            return Err("Malformed line in internal SHA256SUMS.txt.".to_owned());
        };
        if hash_part.len() != 64 || !hash_part.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err("Invalid SHA-256 hash in internal SHA256SUMS.txt.".to_owned());
        }
        let key = rel_part.to_ascii_lowercase();
        if !seen.insert(key) {
            return Err(format!(
                "Duplicate entry in internal SHA256SUMS.txt: {rel_part}"
            ));
        }
        entries.push((rel_part, hash_part.to_ascii_lowercase()));
    }
    if entries.is_empty() {
        return Err("Internal SHA256SUMS.txt is empty.".to_owned());
    }
    Ok(entries)
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let mut file = File::open(path).map_err(|e| format!("Failed opening file for hash: {e}"))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 64 * 1024];
    loop {
        let n = file
            .read(&mut buf)
            .map_err(|e| format!("Failed reading file for hash: {e}"))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(format_hex_lower(&hasher.finalize()))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum ZipEntryPolicy {
    Allow,
    SkipProtectedPlaceholder,
    Reject,
}

fn is_forbidden_windows_segment(seg: &str) -> bool {
    if seg.is_empty()
        || seg == "."
        || seg == ".."
        || seg.contains(':')
        || seg.ends_with('.')
        || seg.ends_with(' ')
    {
        return true;
    }
    let stem = seg.split('.').next().unwrap_or(seg).to_ascii_lowercase();
    WINDOWS_RESERVED_STEMS.contains(&stem.as_str())
}

fn classify_archive_relpath(rel_path: &Path) -> ZipEntryPolicy {
    let mut parts: Vec<String> = Vec::new();
    for comp in rel_path.components() {
        match comp {
            Component::Normal(os) => {
                let s = os.to_string_lossy();
                if is_forbidden_windows_segment(&s) {
                    return ZipEntryPolicy::Reject;
                }
                parts.push(s.into_owned());
            }
            _ => return ZipEntryPolicy::Reject,
        }
    }
    if parts.is_empty() {
        return ZipEntryPolicy::Reject;
    }

    let first_lower = parts[0].to_ascii_lowercase();
    if first_lower == "data" || first_lower == "uploads" || first_lower == "models" {
        if parts.len() == 2 && parts[1].eq_ignore_ascii_case(".gitkeep") {
            return ZipEntryPolicy::SkipProtectedPlaceholder;
        }
        if parts.len() == 2 && first_lower == "models" && parts[1].eq_ignore_ascii_case("README.md")
        {
            return ZipEntryPolicy::Allow;
        }
        return ZipEntryPolicy::Reject;
    }
    if first_lower == "backend" {
        if parts.len() < 2 {
            return ZipEntryPolicy::Reject;
        }
        let second_lower = parts[1].to_ascii_lowercase();
        if second_lower == ".venv"
            || second_lower == "venv"
            || second_lower == ".env"
            || second_lower.starts_with(".env.")
        {
            return ZipEntryPolicy::Reject;
        }
        if second_lower == "pyproject.toml" && parts.len() == 2 {
            return ZipEntryPolicy::Allow;
        }
        if second_lower == "app" && parts.len() >= 3 {
            let leaf_lower = parts[parts.len() - 1].to_ascii_lowercase();
            if leaf_lower == ".env" || leaf_lower.starts_with(".env.") {
                return ZipEntryPolicy::Reject;
            }
            if let Some((_, ext)) = leaf_lower.rsplit_once('.') {
                if FORBIDDEN_BACKEND_APP_EXTS.contains(&ext) {
                    return ZipEntryPolicy::Reject;
                }
            }
            return ZipEntryPolicy::Allow;
        }
        return ZipEntryPolicy::Reject;
    }
    if first_lower == "scripts" {
        if parts.len() == 2 && parts[1].to_ascii_lowercase().ends_with(".py") {
            return ZipEntryPolicy::Allow;
        }
        return ZipEntryPolicy::Reject;
    }
    if parts.len() == 1
        && (parts[0].eq_ignore_ascii_case(TARGET_EXE_NAME)
            || parts[0].eq_ignore_ascii_case("README.md")
            || parts[0].eq_ignore_ascii_case(CHECKSUMS_FILE_NAME))
    {
        return ZipEntryPolicy::Allow;
    }
    ZipEntryPolicy::Reject
}

fn is_zip_entry_symlink(entry: &zip::read::ZipFile<'_, File>) -> bool {
    entry
        .unix_mode()
        .is_some_and(|mode| (mode & 0o170000) == 0o120000)
}

/// Returns `true` if `path` exists and is NOT a symlink or Windows NTFS junction/reparse point.
pub fn is_not_reparse_point(path: &Path) -> bool {
    let Ok(meta) = fs::symlink_metadata(path) else {
        return false;
    };
    if meta.file_type().is_symlink() {
        return false;
    }
    #[cfg(windows)]
    if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
        return false;
    }
    true
}

fn assert_safe_dest_if_exists(path: &Path) -> Result<(), String> {
    if fs::symlink_metadata(path).is_ok() && !is_not_reparse_point(path) {
        return Err(format!(
            "Refused unsafe symlink/junction at destination: {}",
            path.to_string_lossy()
        ));
    }
    Ok(())
}

fn verify_extracted_dir(
    extract_dir: &Path,
    skipped_placeholders: &HashSet<String>,
) -> Result<Vec<String>, String> {
    let mut disk_files: Vec<String> = Vec::new();
    let mut stack = vec![extract_dir.to_path_buf()];
    while let Some(dir) = stack.pop() {
        if !is_not_reparse_point(&dir) {
            return Err("Refused symlink/junction inside extracted staging tree.".to_owned());
        }
        for entry in fs::read_dir(&dir).map_err(|e| format!("Failed reading staging dir: {e}"))? {
            let entry = entry.map_err(|e| format!("Failed inspecting staging entry: {e}"))?;
            let path = entry.path();
            if !is_not_reparse_point(&path) {
                return Err("Refused symlink/junction inside extracted staging tree.".to_owned());
            }
            if path.is_dir() {
                stack.push(path);
            } else if path.is_file() {
                let rel = path
                    .strip_prefix(extract_dir)
                    .map_err(|_| "Staging file escaped extract dir.".to_owned())?;
                if classify_archive_relpath(rel) != ZipEntryPolicy::Allow {
                    return Err(format!(
                        "Refused unexpected staged file: {}",
                        rel.to_string_lossy()
                    ));
                }
                disk_files.push(rel.to_string_lossy().replace('\\', "/"));
            }
        }
    }

    let internal_cs_path = extract_dir.join(CHECKSUMS_FILE_NAME);
    if !internal_cs_path.is_file() || !is_not_reparse_point(&internal_cs_path) {
        return Err("Update archive is missing internal SHA256SUMS.txt.".to_owned());
    }
    let cs_len = internal_cs_path
        .metadata()
        .map_err(|e| format!("Failed stating internal SHA256SUMS.txt: {e}"))?
        .len();
    if cs_len == 0 || cs_len > MAX_CHECKSUMS_BYTES {
        return Err("Internal SHA256SUMS.txt size is invalid or exceeds 64 KB limit.".to_owned());
    }
    let cs_text = fs::read_to_string(&internal_cs_path)
        .map_err(|e| format!("Failed reading internal SHA256SUMS.txt: {e}"))?;
    let expected_entries = parse_all_checksums(&cs_text)?;

    let cs_lower = CHECKSUMS_FILE_NAME.to_ascii_lowercase();
    let disk_set: HashSet<String> = disk_files
        .iter()
        .map(|s| s.to_ascii_lowercase())
        .filter(|s| s != &cs_lower)
        .collect();
    if !disk_set.contains(&TARGET_EXE_NAME.to_ascii_lowercase()) {
        return Err(format!("Update archive is missing {TARGET_EXE_NAME}."));
    }

    let mut verified_set: HashSet<String> = HashSet::new();
    for (rel, expected_hash) in expected_entries {
        if skipped_placeholders
            .iter()
            .any(|s| s.eq_ignore_ascii_case(&rel))
        {
            continue;
        }
        let rel_path = Path::new(&rel);
        let policy = classify_archive_relpath(rel_path);
        if policy == ZipEntryPolicy::SkipProtectedPlaceholder {
            continue;
        }
        if policy != ZipEntryPolicy::Allow {
            return Err(format!(
                "Internal checksum manifest references disallowed path: {rel}"
            ));
        }
        let lower = rel.to_ascii_lowercase();
        if !disk_set.contains(&lower) {
            return Err(format!(
                "Internal checksum manifest references missing file: {rel}"
            ));
        }
        let actual_hash = sha256_file(&extract_dir.join(rel.replace('/', "\\")))?;
        if actual_hash != expected_hash {
            return Err(format!(
                "SHA-256 verification failed for extracted file: {rel}"
            ));
        }
        verified_set.insert(lower);
    }

    // Fail closed if ANY extracted file was omitted from internal SHA256SUMS.txt.
    if verified_set != disk_set {
        let missing: Vec<&String> = disk_set.difference(&verified_set).collect();
        return Err(format!(
            "Update archive contains unlisted unverified file(s): {:?}",
            missing
        ));
    }
    Ok(disk_files)
}

pub fn extract_and_verify_archive(
    zip_path: &Path,
    extract_dir: &Path,
) -> Result<Vec<String>, String> {
    fs::create_dir_all(extract_dir)
        .map_err(|e| format!("Failed creating extraction directory: {e}"))?;
    let file = File::open(zip_path).map_err(|e| format!("Failed opening archive: {e}"))?;
    let mut archive =
        ZipArchive::new(file).map_err(|e| format!("Downloaded file is not a valid ZIP: {e}"))?;

    if archive.len() > MAX_EXTRACTED_FILES {
        return Err("Update archive contains too many entries.".to_owned());
    }

    let mut total_bytes: u64 = 0;
    let mut seen_lower: HashSet<String> = HashSet::new();
    let mut skipped_placeholders: HashSet<String> = HashSet::new();

    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| format!("Failed reading archive entry: {e}"))?;
        if is_zip_entry_symlink(&entry) {
            return Err("Refused update archive containing symbolic links.".to_owned());
        }
        let Some(rel_path) = entry.enclosed_name() else {
            return Err("Refused update archive containing unsafe path traversal.".to_owned());
        };
        if entry.is_dir() {
            continue;
        }
        let rel_str = rel_path.to_string_lossy().replace('\\', "/");
        if !seen_lower.insert(rel_str.to_ascii_lowercase()) {
            return Err(format!("Refused duplicate entry in archive: {rel_str}"));
        }
        match classify_archive_relpath(&rel_path) {
            ZipEntryPolicy::Allow => {}
            ZipEntryPolicy::SkipProtectedPlaceholder => {
                skipped_placeholders.insert(rel_str);
                continue;
            }
            ZipEntryPolicy::Reject => {
                return Err(format!(
                    "Refused update archive entry outside allowlist: {rel_str}"
                ));
            }
        }

        let dest = extract_dir.join(&rel_path);
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent)
                .map_err(|e| format!("Failed creating extracted directory: {e}"))?;
        }
        let mut out =
            File::create(&dest).map_err(|e| format!("Failed creating extracted file: {e}"))?;
        let mut buf = [0u8; 32 * 1024];
        loop {
            let n = entry
                .read(&mut buf)
                .map_err(|e| format!("Failed extracting archive file: {e}"))?;
            if n == 0 {
                break;
            }
            total_bytes = total_bytes.saturating_add(n as u64);
            if total_bytes > MAX_EXTRACTED_BYTES {
                return Err("Extracted archive exceeded 250 MB safety limit.".to_owned());
            }
            out.write_all(&buf[..n])
                .map_err(|e| format!("Failed writing extracted file: {e}"))?;
        }
    }

    verify_extracted_dir(extract_dir, &skipped_placeholders)
}

fn staging_root_dir() -> Result<PathBuf, String> {
    let base = env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .ok_or_else(|| "LOCALAPPDATA environment variable is unavailable.".to_owned())?;
    Ok(base.join(STAGING_SUBDIR).join(STAGING_LEAF))
}

fn create_staging_run_dir() -> Result<PathBuf, String> {
    let root = staging_root_dir()?;
    fs::create_dir_all(&root).map_err(|e| format!("Failed creating staging directory: {e}"))?;
    if !is_not_reparse_point(&root) {
        return Err("Refused symlinked/junctioned update staging root.".to_owned());
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let run_dir = root.join(format!("{nanos}-{}", std::process::id()));
    fs::create_dir_all(&run_dir).map_err(|e| format!("Failed creating staging run dir: {e}"))?;
    Ok(run_dir)
}

fn validate_update_app_root(app_root: &Path, check_current_exe: bool) -> Result<(), String> {
    if cfg!(debug_assertions) || app_root.join(".git").exists() {
        return Err(
            "In-place self-update is disabled in development/git checkouts. Download releases manually instead."
                .to_owned(),
        );
    }
    if !is_not_reparse_point(app_root) {
        return Err("Refused symlinked/junctioned application root directory.".to_owned());
    }
    if check_current_exe {
        let current_exe = env::current_exe()
            .map_err(|e| format!("Failed resolving running executable path: {e}"))?;
        let canon_root = app_root
            .canonicalize()
            .map_err(|e| format!("Failed canonicalizing app root: {e}"))?;
        let canon_exe = current_exe
            .canonicalize()
            .map_err(|e| format!("Failed canonicalizing running executable: {e}"))?;
        if !canon_exe.starts_with(&canon_root) {
            return Err("Running executable is outside the detected application root.".to_owned());
        }
    }
    Ok(())
}

pub fn apply_app_update_blocking(
    app: &AppHandle,
    update_mgr: &UpdateManager,
    backend_mgr: &BackendManager,
    runtime_mgr: &RuntimeManager,
    req: ApplyUpdateRequest,
) -> Result<(), String> {
    update_mgr.try_begin()?;
    let _guard = UpdateFlightGuard {
        manager: update_mgr,
    };

    let result = apply_app_update_inner(app, backend_mgr, runtime_mgr, req);
    if let Err(ref msg) = result {
        emit_progress(app, "error", None, 0, None, msg, true, Some(false));
    }
    result
}

fn apply_app_update_inner(
    app: &AppHandle,
    backend_mgr: &BackendManager,
    runtime_mgr: &RuntimeManager,
    req: ApplyUpdateRequest,
) -> Result<(), String> {
    if !is_safe_version_label(&req.target_version) {
        return Err("Invalid target version label.".to_owned());
    }
    let current_ver = parse_simple_semver(env!("CARGO_PKG_VERSION"))
        .ok_or_else(|| "Current version is invalid.".to_owned())?;
    let target_ver = parse_simple_semver(&req.target_version)
        .ok_or_else(|| "Target version is invalid.".to_owned())?;
    if target_ver <= current_ver {
        return Err("Refused update that is not newer than installed version.".to_owned());
    }

    let (asset_url, asset_tag) =
        validate_github_release_asset_url(&req.asset_url, PORTABLE_ZIP_NAME)?;
    let (checksums_url, cs_tag) =
        validate_github_release_asset_url(&req.checksums_url, CHECKSUMS_FILE_NAME)?;
    if asset_tag != cs_tag {
        return Err("Release asset and checksums tags do not match.".to_owned());
    }
    if parse_simple_semver(&asset_tag) != Some(target_ver) {
        return Err("Release URL tag does not match requested target version.".to_owned());
    }

    let backend_dir = locate_backend_dir()?;
    let app_root = strip_windows_verbatim_prefix(resolve_app_root(&backend_dir));
    validate_update_app_root(&app_root, true)?;

    let staging_dir = create_staging_run_dir()?;
    let mut keep_staging = false;

    let res = (|| -> Result<(), String> {
        let client = build_http_client()?;

        emit_progress(
            app,
            "downloading",
            Some(0),
            0,
            None,
            "Fetching SHA256SUMS.txt...",
            false,
            None,
        );
        let cs_bytes = download_bytes_capped(&client, &checksums_url, MAX_CHECKSUMS_BYTES)?;
        let cs_text = String::from_utf8(cs_bytes)
            .map_err(|_| "Downloaded SHA256SUMS.txt is not valid UTF-8.".to_owned())?;
        let expected_sha = parse_sha256_for_file(&cs_text, PORTABLE_ZIP_NAME).ok_or_else(|| {
            format!("SHA256SUMS.txt does not contain an entry for {PORTABLE_ZIP_NAME}.")
        })?;

        let zip_path = staging_dir.join(PORTABLE_ZIP_NAME);
        let (downloaded, actual_sha) = download_file_with_sha256(
            &client,
            &asset_url,
            &zip_path,
            MAX_ZIP_BYTES,
            |bytes, total, pct| {
                emit_progress(
                    app,
                    "downloading",
                    pct,
                    bytes,
                    total,
                    &format!("Downloading {PORTABLE_ZIP_NAME}..."),
                    false,
                    None,
                );
            },
        )?;

        emit_progress(
            app,
            "verifying",
            Some(100),
            downloaded,
            Some(downloaded),
            "Verifying SHA-256 checksum...",
            false,
            None,
        );
        if actual_sha != expected_sha {
            return Err(
                "SHA-256 mismatch on downloaded release archive; update aborted.".to_owned(),
            );
        }

        emit_progress(
            app,
            "extracting",
            Some(100),
            downloaded,
            Some(downloaded),
            "Extracting and verifying package files...",
            false,
            None,
        );
        let extract_dir = staging_dir.join("extracted");
        extract_and_verify_archive(&zip_path, &extract_dir)?;

        let current_exe =
            env::current_exe().map_err(|e| format!("Failed resolving current executable: {e}"))?;
        let helper_exe = staging_dir.join(UPDATER_HELPER_EXE);
        fs::copy(&current_exe, &helper_exe)
            .map_err(|e| format!("Failed preparing updater helper: {e}"))?;

        let manifest = UpdateManifest {
            parent_pid: std::process::id(),
            app_root: app_root.to_string_lossy().into_owned(),
            staging_dir: staging_dir.to_string_lossy().into_owned(),
            target_exe_name: TARGET_EXE_NAME.to_owned(),
            target_version: req.target_version.trim().to_owned(),
        };
        let manifest_path = staging_dir.join("manifest.json");
        let manifest_json = serde_json::to_vec_pretty(&manifest)
            .map_err(|e| format!("Failed serializing update manifest: {e}"))?;
        fs::write(&manifest_path, manifest_json)
            .map_err(|e| format!("Failed writing update manifest: {e}"))?;

        // Shut down supervised children so backend/app files are unlocked before spawning helper.
        runtime_mgr.shutdown();
        backend_mgr.shutdown();

        let mut cmd = Command::new(&helper_exe);
        cmd.arg("--apply-update")
            .arg(&manifest_path)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS);
        cmd.spawn()
            .map_err(|e| format!("Failed launching staged updater helper: {e}"))?;

        emit_progress(
            app,
            "restarting",
            Some(100),
            downloaded,
            Some(downloaded),
            "Applying update and restarting...",
            true,
            Some(true),
        );

        keep_staging = true;
        let app_handle = app.clone();
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(200));
            app_handle.exit(0);
        });
        Ok(())
    })();

    if !keep_staging {
        let _ = fs::remove_dir_all(&staging_dir);
    }
    res
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> io::Result<()> {
    if !is_not_reparse_point(src) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Refused symlink/junction source directory",
        ));
    }
    if fs::symlink_metadata(dst).is_ok() && !is_not_reparse_point(dst) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Refused symlink/junction destination directory",
        ));
    }
    fs::create_dir_all(dst)?;
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let path = entry.path();
        if !is_not_reparse_point(&path) {
            continue;
        }
        let target = dst.join(entry.file_name());
        if fs::symlink_metadata(&target).is_ok() && !is_not_reparse_point(&target) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Refused symlink/junction destination entry",
            ));
        }
        if path.is_dir() {
            copy_dir_recursive(&path, &target)?;
        } else if path.is_file() {
            fs::copy(&path, &target)?;
        }
    }
    Ok(())
}

fn copy_file_atomic(src: &Path, dst: &Path) -> io::Result<()> {
    if let Some(parent) = dst.parent() {
        fs::create_dir_all(parent)?;
        if !is_not_reparse_point(parent) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "Refused symlink/junction destination parent",
            ));
        }
    }
    if fs::symlink_metadata(dst).is_ok() && !is_not_reparse_point(dst) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "Refused symlink/junction destination file",
        ));
    }
    let tmp = dst.with_extension("update_tmp");
    fs::copy(src, &tmp)?;
    if let Err(err) = fs::rename(&tmp, dst) {
        let _ = fs::remove_file(&tmp);
        if dst.exists() {
            let bak = dst.with_extension("update_bak");
            let _ = fs::remove_file(&bak);
            fs::rename(dst, &bak)?;
            if let Err(copy_err) = fs::copy(src, dst) {
                let _ = fs::rename(&bak, dst);
                return Err(copy_err);
            }
            let _ = fs::remove_file(&bak);
            return Ok(());
        }
        return Err(err);
    }
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn restore_previous_files(
    app_root: &Path,
    live_exe: &Path,
    exe_bak: &Path,
    had_live_exe: bool,
    live_app: &Path,
    app_bak: &Path,
    had_live_app: bool,
    backed_up_files: &[(PathBuf, PathBuf)],
) {
    for (dst, bak) in backed_up_files {
        let _ = fs::remove_file(dst);
        let _ = fs::rename(bak, dst);
    }
    if had_live_app && app_bak.is_dir() {
        let _ = fs::remove_dir_all(live_app);
        let _ = fs::rename(app_bak, live_app);
    }
    if had_live_exe && exe_bak.is_file() {
        let _ = fs::remove_file(live_exe);
        let _ = fs::rename(exe_bak, live_exe);
    }
    let _ = app_root;
}

/// Applies allowlisted extracted files over `app_root`, strictly preserving user directories
/// (`data/`, `uploads/`, `models/` weights, `backend/.env`, `backend/.venv/`).
pub fn apply_staged_files(
    extract_dir: &Path,
    app_root: &Path,
    target_exe_name: &str,
) -> Result<(), String> {
    if target_exe_name != TARGET_EXE_NAME {
        return Err("Refused unexpected target executable name.".to_owned());
    }
    if !is_not_reparse_point(app_root) {
        return Err("Refused symlink/junction application root.".to_owned());
    }

    let staged_exe = extract_dir.join(target_exe_name);
    if !staged_exe.is_file() || !is_not_reparse_point(&staged_exe) {
        return Err("Staged executable is missing.".to_owned());
    }
    let live_exe = app_root.join(target_exe_name);
    let exe_bak = app_root.join(format!("{target_exe_name}.bak"));
    assert_safe_dest_if_exists(&live_exe)?;
    assert_safe_dest_if_exists(&exe_bak)?;
    let _ = fs::remove_file(&exe_bak);

    let mut had_live_exe = false;
    if live_exe.exists() {
        let mut renamed = false;
        for _ in 0..20 {
            match fs::rename(&live_exe, &exe_bak) {
                Ok(()) => {
                    renamed = true;
                    had_live_exe = true;
                    break;
                }
                Err(_) => thread::sleep(Duration::from_millis(250)),
            }
        }
        if !renamed {
            return Err("Could not unlock running executable for replacement.".to_owned());
        }
    }
    if let Err(err) = fs::copy(&staged_exe, &live_exe) {
        if had_live_exe {
            let _ = fs::rename(&exe_bak, &live_exe);
        }
        return Err(format!("Failed installing new executable: {err}"));
    }

    // 2. Swap backend/app/ with backend/app.bak rollback (never touching backend/.venv or .env).
    let live_backend = app_root.join("backend");
    let live_app = live_backend.join("app");
    let app_bak = live_backend.join("app.bak");
    assert_safe_dest_if_exists(&live_backend)?;
    assert_safe_dest_if_exists(&live_app)?;
    assert_safe_dest_if_exists(&app_bak)?;

    let staged_app = extract_dir.join("backend").join("app");
    let mut had_live_app = false;
    if staged_app.is_dir() {
        let _ = fs::remove_dir_all(&app_bak);
        had_live_app = live_app.is_dir();
        if had_live_app {
            if let Err(e) = fs::rename(&live_app, &app_bak) {
                if had_live_exe {
                    let _ = fs::remove_file(&live_exe);
                    let _ = fs::rename(&exe_bak, &live_exe);
                }
                return Err(format!("Failed backing up backend/app: {e}"));
            }
        }
        if let Err(err) = copy_dir_recursive(&staged_app, &live_app) {
            restore_previous_files(
                app_root,
                &live_exe,
                &exe_bak,
                had_live_exe,
                &live_app,
                &app_bak,
                had_live_app,
                &[],
            );
            return Err(format!("Failed installing backend/app: {err}"));
        }
    }

    // 3. Copy allowlisted metadata/script files with per-file backup & rollback.
    let mut file_pairs: Vec<(PathBuf, PathBuf)> = Vec::new();
    for rel in [
        "backend/pyproject.toml",
        "README.md",
        CHECKSUMS_FILE_NAME,
        "models/README.md",
    ] {
        let src = extract_dir.join(rel.replace('/', "\\"));
        if src.is_file() {
            file_pairs.push((src, app_root.join(rel.replace('/', "\\"))));
        }
    }
    let staged_scripts = extract_dir.join("scripts");
    if staged_scripts.is_dir() {
        let live_scripts = app_root.join("scripts");
        assert_safe_dest_if_exists(&live_scripts)?;
        if let Ok(entries) = fs::read_dir(&staged_scripts) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_file()
                    && is_not_reparse_point(&path)
                    && path
                        .extension()
                        .and_then(|e| e.to_str())
                        .is_some_and(|e| e.eq_ignore_ascii_case("py"))
                {
                    file_pairs.push((path, live_scripts.join(entry.file_name())));
                }
            }
        }
    }

    let mut backed_up: Vec<(PathBuf, PathBuf)> = Vec::new();
    for (src, dst) in file_pairs {
        if let Err(err) = assert_safe_dest_if_exists(&dst) {
            restore_previous_files(
                app_root,
                &live_exe,
                &exe_bak,
                had_live_exe,
                &live_app,
                &app_bak,
                had_live_app,
                &backed_up,
            );
            return Err(err);
        }
        if dst.is_file() {
            let bak = dst.with_extension("update_rollback");
            let _ = fs::remove_file(&bak);
            if fs::copy(&dst, &bak).is_ok() {
                backed_up.push((dst.clone(), bak));
            }
        }
        if let Err(err) = copy_file_atomic(&src, &dst) {
            restore_previous_files(
                app_root,
                &live_exe,
                &exe_bak,
                had_live_exe,
                &live_app,
                &app_bak,
                had_live_app,
                &backed_up,
            );
            return Err(format!("Failed copying {}: {err}", dst.to_string_lossy()));
        }
    }

    for (_, bak) in backed_up {
        let _ = fs::remove_file(bak);
    }
    let _ = fs::remove_dir_all(&app_bak);
    let _ = fs::remove_file(&exe_bak);
    Ok(())
}

#[cfg(windows)]
fn wait_for_parent_exit(pid: u32, timeout_ms: u32) -> bool {
    use windows_sys::Win32::Foundation::{CloseHandle, WAIT_OBJECT_0};
    use windows_sys::Win32::System::Threading::{
        OpenProcess, WaitForSingleObject, PROCESS_SYNCHRONIZE,
    };
    if pid == 0 {
        return true;
    }
    // SAFETY: `OpenProcess` with `PROCESS_SYNCHRONIZE` returns a valid handle or null;
    // we always close non-null handles after waiting.
    unsafe {
        let handle = OpenProcess(PROCESS_SYNCHRONIZE, 0, pid);
        if handle.is_null() {
            return true;
        }
        let wait_res = WaitForSingleObject(handle, timeout_ms);
        let _ = CloseHandle(handle);
        wait_res == WAIT_OBJECT_0
    }
}

#[cfg(not(windows))]
fn wait_for_parent_exit(_pid: u32, _timeout_ms: u32) -> bool {
    thread::sleep(Duration::from_millis(500));
    true
}

/// Entrypoint invoked at the very start of `main()` before Tauri initializes.
/// Returns `Some(exit_code)` when running in detached `--apply-update` mode.
pub fn maybe_run_apply_mode() -> Option<i32> {
    if cfg!(debug_assertions) {
        return None;
    }
    let args: Vec<String> = env::args().collect();
    if args.len() != 3 || args[1] != "--apply-update" {
        return None;
    }
    let manifest_path = PathBuf::from(&args[2]);
    let code = match run_apply_from_manifest(&manifest_path) {
        Ok(()) => 0,
        Err(_) => 1,
    };
    Some(code)
}

fn run_apply_from_manifest(manifest_path: &Path) -> Result<(), String> {
    let staging_root_raw = staging_root_dir()?;
    if !is_not_reparse_point(&staging_root_raw) {
        return Err("Refused symlinked/junctioned staging root.".to_owned());
    }
    let staging_root = staging_root_raw
        .canonicalize()
        .map_err(|e| format!("Staging root missing: {e}"))?;
    let canon_manifest = manifest_path
        .canonicalize()
        .map_err(|e| format!("Manifest path missing: {e}"))?;
    if !canon_manifest.starts_with(&staging_root) || !is_not_reparse_point(&canon_manifest) {
        return Err("Refused manifest outside update-staging root.".to_owned());
    }
    let raw = fs::read_to_string(&canon_manifest)
        .map_err(|e| format!("Failed reading update manifest: {e}"))?;
    let manifest: UpdateManifest =
        serde_json::from_str(&raw).map_err(|e| format!("Invalid update manifest JSON: {e}"))?;

    let staging_dir = PathBuf::from(&manifest.staging_dir);
    let canon_staging = staging_dir
        .canonicalize()
        .map_err(|e| format!("Staging dir missing: {e}"))?;
    if !canon_staging.starts_with(&staging_root)
        || canon_staging == staging_root
        || !is_not_reparse_point(&canon_staging)
    {
        return Err("Refused staging_dir outside update-staging root.".to_owned());
    }

    let app_root = PathBuf::from(&manifest.app_root);
    if !app_root.is_dir() {
        return Err("Invalid application root directory.".to_owned());
    }
    validate_update_app_root(&app_root, false)?;
    if manifest.target_exe_name != TARGET_EXE_NAME {
        return Err("Invalid target executable name in manifest.".to_owned());
    }

    if !wait_for_parent_exit(manifest.parent_pid, PARENT_EXIT_TIMEOUT_MS) {
        return Err("Timed out waiting for parent process to exit.".to_owned());
    }

    // Re-verify extracted tree right before swapping to eliminate TOCTOU tampering.
    let extract_dir = canon_staging.join("extracted");
    verify_extracted_dir(&extract_dir, &HashSet::new())?;

    apply_staged_files(&extract_dir, &app_root, &manifest.target_exe_name)?;

    let new_exe = app_root.join(&manifest.target_exe_name);
    let mut cmd = Command::new(&new_exe);
    cmd.current_dir(&app_root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NEW_PROCESS_GROUP);
    let _ = cmd.spawn();

    Ok(())
}

/// Best-effort cleanup of `.bak` and stale (>1 hour) staging folders on normal app startup.
pub fn cleanup_stale_update_artifacts() {
    if let Ok(backend_dir) = locate_backend_dir() {
        let app_root = resolve_app_root(&backend_dir);
        if is_not_reparse_point(&app_root) {
            let exe_bak = app_root.join(format!("{TARGET_EXE_NAME}.bak"));
            if is_not_reparse_point(&exe_bak) {
                let _ = fs::remove_file(exe_bak);
            }
            let app_bak = app_root.join("backend").join("app.bak");
            if is_not_reparse_point(&app_bak) {
                let _ = fs::remove_dir_all(app_bak);
            }
        }
    }
    if let Ok(root) = staging_root_dir() {
        if !is_not_reparse_point(&root) {
            return;
        }
        let now = SystemTime::now();
        if let Ok(entries) = fs::read_dir(&root) {
            for entry in entries.flatten() {
                let path = entry.path();
                if path.is_dir() && is_not_reparse_point(&path) {
                    let is_stale = path
                        .metadata()
                        .and_then(|m| m.modified())
                        .ok()
                        .and_then(|t| now.duration_since(t).ok())
                        .is_some_and(|age| age > STALE_STAGING_AGE);
                    if is_stale {
                        let _ = fs::remove_dir_all(&path);
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use zip::write::SimpleFileOptions;

    fn unique_temp_dir(prefix: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = env::temp_dir().join(format!("{prefix}_{}_{}", std::process::id(), nanos));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn validates_github_asset_and_redirect_urls_strictly() {
        let ok_zip =
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip";
        let ok_cs = "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/SHA256SUMS.txt";
        assert_eq!(
            validate_github_release_asset_url(ok_zip, PORTABLE_ZIP_NAME)
                .unwrap()
                .1,
            "v2.1.0"
        );
        assert_eq!(
            validate_github_release_asset_url(ok_cs, CHECKSUMS_FILE_NAME)
                .unwrap()
                .1,
            "v2.1.0"
        );

        let bad_cases = [
            "http://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://evil.example/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com/other/repo/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/../FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip?a=1",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip#x",
            "https://user:pw@github.com/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com:8443/mtv287/Football-AI/releases/download/v2.1.0/FootballAI-win64x.zip",
            "https://github.com/mtv287/Football-AI/releases/download/v2.1.0/other.zip",
        ];
        for bad in bad_cases {
            assert!(
                validate_github_release_asset_url(bad, PORTABLE_ZIP_NAME).is_err(),
                "expected rejection for {bad}"
            );
        }

        assert!(validate_redirect_target(
            &Url::parse("https://objects.githubusercontent.com/abc/file.zip").unwrap()
        ));
        assert!(validate_redirect_target(
            &Url::parse("https://release-assets.githubusercontent.com/abc/file.zip").unwrap()
        ));
        assert!(!validate_redirect_target(
            &Url::parse("http://objects.githubusercontent.com/abc/file.zip").unwrap()
        ));
        assert!(!validate_redirect_target(
            &Url::parse("https://evil.example/file.zip").unwrap()
        ));
    }

    #[test]
    fn parses_sha256_sums_lines() {
        let valid_hash = "a".repeat(64);
        let text = format!("# comment\n{valid_hash}  FootballAI-win64x.zip\n");
        assert_eq!(
            parse_sha256_for_file(&text, "FootballAI-win64x.zip").as_deref(),
            Some(valid_hash.as_str())
        );
        assert!(parse_sha256_for_file(&text, "other.zip").is_none());
        assert!(
            parse_sha256_for_file("badhash  FootballAI-win64x.zip", "FootballAI-win64x.zip")
                .is_none()
        );
    }

    #[test]
    fn classifies_archive_paths_and_blocks_protected_dirs() {
        assert_eq!(
            classify_archive_relpath(Path::new("FOOTBALL AI.exe")),
            ZipEntryPolicy::Allow
        );
        assert_eq!(
            classify_archive_relpath(Path::new("backend/app/main.py")),
            ZipEntryPolicy::Allow
        );
        assert_eq!(
            classify_archive_relpath(Path::new("backend/pyproject.toml")),
            ZipEntryPolicy::Allow
        );
        assert_eq!(
            classify_archive_relpath(Path::new("scripts/verify_env.py")),
            ZipEntryPolicy::Allow
        );
        assert_eq!(
            classify_archive_relpath(Path::new("models/README.md")),
            ZipEntryPolicy::Allow
        );
        assert_eq!(
            classify_archive_relpath(Path::new("data/.gitkeep")),
            ZipEntryPolicy::SkipProtectedPlaceholder
        );
        assert_eq!(
            classify_archive_relpath(Path::new("models/.gitkeep")),
            ZipEntryPolicy::SkipProtectedPlaceholder
        );

        let rejected = [
            "data/football_ai.db",
            "uploads/clip.mp4",
            "models/yolo11n.pt",
            "backend/.env",
            "backend/.env.local",
            "backend/.venv/pyvenv.cfg",
            "backend/app/.env",
            "backend/app/evil.dll",
            "backend/app/evil.exe",
            "backend/app/model.pt",
            "backend/app/CON.py",
            "../evil.exe",
            "scripts/evil.ps1",
            "random.dll",
        ];
        for path in rejected {
            assert_eq!(
                classify_archive_relpath(Path::new(path)),
                ZipEntryPolicy::Reject,
                "expected reject for {path}"
            );
        }
    }

    #[test]
    fn extracts_verified_zip_and_applies_update_preserving_user_data() {
        let base = unique_temp_dir("fai_updater_test");
        let zip_path = base.join(PORTABLE_ZIP_NAME);
        let extract_dir = base.join("extracted");
        let app_root = base.join("app");

        fs::create_dir_all(app_root.join("backend/app")).unwrap();
        fs::create_dir_all(app_root.join("backend/.venv")).unwrap();
        fs::create_dir_all(app_root.join("data")).unwrap();
        fs::create_dir_all(app_root.join("uploads")).unwrap();
        fs::create_dir_all(app_root.join("models")).unwrap();
        fs::write(app_root.join(TARGET_EXE_NAME), b"old-exe").unwrap();
        fs::write(app_root.join("backend/app/main.py"), b"# old main").unwrap();
        fs::write(app_root.join("backend/.env"), b"FAI_SECRET=keep").unwrap();
        fs::write(app_root.join("backend/.venv/pyvenv.cfg"), b"home = C:\\py").unwrap();
        fs::write(app_root.join("data/football_ai.db"), b"user-db-bytes").unwrap();
        fs::write(app_root.join("uploads/clip.mp4"), b"user-video-bytes").unwrap();
        fs::write(app_root.join("models/yolo11n.pt"), b"user-weights-bytes").unwrap();

        let new_exe = b"new-exe-v2.1.0";
        let new_main = b"# new main v2.1.0";
        let new_toml = b"[project]\nversion = \"2.1.0\"\n";
        let new_readme = b"# README v2.1.0\n";
        let exe_hash = format_hex_lower(&Sha256::digest(new_exe));
        let main_hash = format_hex_lower(&Sha256::digest(new_main));
        let toml_hash = format_hex_lower(&Sha256::digest(new_toml));
        let readme_hash = format_hex_lower(&Sha256::digest(new_readme));
        let cs = format!(
            "{exe_hash}  FOOTBALL AI.exe\n{main_hash}  backend/app/main.py\n{toml_hash}  backend/pyproject.toml\n{readme_hash}  README.md\n"
        );

        {
            let f = File::create(&zip_path).unwrap();
            let mut writer = zip::ZipWriter::new(f);
            let opts = SimpleFileOptions::default();
            writer.start_file("FOOTBALL AI.exe", opts).unwrap();
            writer.write_all(new_exe).unwrap();
            writer.start_file("backend/app/main.py", opts).unwrap();
            writer.write_all(new_main).unwrap();
            writer.start_file("backend/pyproject.toml", opts).unwrap();
            writer.write_all(new_toml).unwrap();
            writer.start_file("README.md", opts).unwrap();
            writer.write_all(new_readme).unwrap();
            writer.start_file("data/.gitkeep", opts).unwrap();
            writer.write_all(b"").unwrap();
            writer.start_file("SHA256SUMS.txt", opts).unwrap();
            writer.write_all(cs.as_bytes()).unwrap();
            writer.finish().unwrap();
        }

        extract_and_verify_archive(&zip_path, &extract_dir).expect("valid zip must verify");
        apply_staged_files(&extract_dir, &app_root, TARGET_EXE_NAME).expect("apply must succeed");

        assert_eq!(fs::read(app_root.join(TARGET_EXE_NAME)).unwrap(), new_exe);
        assert_eq!(
            fs::read(app_root.join("backend/app/main.py")).unwrap(),
            new_main
        );
        assert_eq!(
            fs::read(app_root.join("backend/pyproject.toml")).unwrap(),
            new_toml
        );
        assert_eq!(fs::read(app_root.join("README.md")).unwrap(), new_readme);

        assert_eq!(
            fs::read(app_root.join("backend/.env")).unwrap(),
            b"FAI_SECRET=keep"
        );
        assert_eq!(
            fs::read(app_root.join("backend/.venv/pyvenv.cfg")).unwrap(),
            b"home = C:\\py"
        );
        assert_eq!(
            fs::read(app_root.join("data/football_ai.db")).unwrap(),
            b"user-db-bytes"
        );
        assert_eq!(
            fs::read(app_root.join("uploads/clip.mp4")).unwrap(),
            b"user-video-bytes"
        );
        assert_eq!(
            fs::read(app_root.join("models/yolo11n.pt")).unwrap(),
            b"user-weights-bytes"
        );

        let _ = fs::remove_dir_all(&base);
    }

    #[test]
    fn rejects_tampered_or_unlisted_files_in_internal_checksums() {
        let base = unique_temp_dir("fai_updater_tamper");
        let zip_path = base.join(PORTABLE_ZIP_NAME);
        let extract_dir = base.join("extracted");

        // Tampered hash
        {
            let f = File::create(&zip_path).unwrap();
            let mut writer = zip::ZipWriter::new(f);
            let opts = SimpleFileOptions::default();
            writer.start_file("FOOTBALL AI.exe", opts).unwrap();
            writer.write_all(b"tampered").unwrap();
            writer.start_file("SHA256SUMS.txt", opts).unwrap();
            let bad = format!("{}  FOOTBALL AI.exe\n", "0".repeat(64));
            writer.write_all(bad.as_bytes()).unwrap();
            writer.finish().unwrap();
        }
        let err = extract_and_verify_archive(&zip_path, &extract_dir).unwrap_err();
        assert!(err.contains("SHA-256 verification failed"));

        // Unlisted extra file omitted from SHA256SUMS.txt
        let _ = fs::remove_dir_all(&extract_dir);
        {
            let f = File::create(&zip_path).unwrap();
            let mut writer = zip::ZipWriter::new(f);
            let opts = SimpleFileOptions::default();
            writer.start_file("FOOTBALL AI.exe", opts).unwrap();
            writer.write_all(b"ok-exe").unwrap();
            writer.start_file("backend/app/sneaky.py", opts).unwrap();
            writer.write_all(b"# unlisted").unwrap();
            writer.start_file("SHA256SUMS.txt", opts).unwrap();
            let ok_hash = format_hex_lower(&Sha256::digest(b"ok-exe"));
            writer
                .write_all(format!("{ok_hash}  FOOTBALL AI.exe\n").as_bytes())
                .unwrap();
            writer.finish().unwrap();
        }
        let err2 = extract_and_verify_archive(&zip_path, &extract_dir).unwrap_err();
        assert!(err2.contains("unlisted unverified"));

        let _ = fs::remove_dir_all(&base);
    }
}
