//! Native Win32 file picker and desktop-token-authenticated video path linking.
//!
//! Security invariants:
//! - Uses Win32 `GetOpenFileNameW` directly via `windows-sys` (zero `tauri-plugin-dialog`,
//!   zero `tauri-plugin-fs` capabilities, zero shell execution).
//! - Chosen paths are validated in Rust (absolute local drive, no UNC/device prefix,
//!   no symlink/reparse point, allowed extension) BEFORE calling the loopback backend.
//! - Backend calls include the per-launch random `X-FAI-Desktop-Token` header held strictly
//!   in Rust memory (never exposed to WebView JS or command-line argv).

use std::fs;
use std::path::{Path, PathBuf};
use std::time::Duration;

use reqwest::blocking::Client;
use reqwest::redirect::Policy;
use serde_json::{json, Value};

use crate::backend::BackendManager;

const ALLOWED_VIDEO_EXTENSIONS: &[&str] = &["mp4", "mov", "mkv", "avi"];
const LINK_HTTP_TIMEOUT: Duration = Duration::from_secs(20);
const MAX_PATH_CHARS: usize = 1024;
const MAX_ERROR_BODY_BYTES: usize = 8 * 1024;

#[cfg(windows)]
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;

/// Opens a native Windows open-file dialog filtered to match video extensions.
/// Returns `Ok(None)` if the user cancels.
#[cfg(windows)]
pub fn pick_local_video_file() -> Result<Option<PathBuf>, String> {
    use std::os::windows::ffi::OsStringExt;
    use windows_sys::Win32::UI::Controls::Dialogs::{
        GetOpenFileNameW, OFN_EXPLORER, OFN_FILEMUSTEXIST, OFN_HIDEREADONLY, OFN_NOCHANGEDIR,
        OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };

    // Double-NUL terminated UTF-16 filter string.
    let filter_utf16: Vec<u16> =
        "Match Videos (*.mp4;*.mov;*.mkv;*.avi)\0*.mp4;*.mov;*.mkv;*.avi\0\0"
            .encode_utf16()
            .collect();
    let title_utf16: Vec<u16> = "Select Match Video (Zero-Copy Link)\0"
        .encode_utf16()
        .collect();
    let mut file_buf = vec![0u16; 4096];

    let mut ofn: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    ofn.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    ofn.lpstrFilter = filter_utf16.as_ptr();
    ofn.lpstrFile = file_buf.as_mut_ptr();
    ofn.nMaxFile = file_buf.len() as u32;
    ofn.lpstrTitle = title_utf16.as_ptr();
    ofn.Flags =
        OFN_EXPLORER | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_HIDEREADONLY | OFN_NOCHANGEDIR;

    let ok = unsafe { GetOpenFileNameW(&mut ofn) };
    if ok == 0 {
        return Ok(None);
    }

    let len = file_buf
        .iter()
        .position(|&c| c == 0)
        .unwrap_or(file_buf.len());
    if len == 0 {
        return Ok(None);
    }
    let os_str = std::ffi::OsString::from_wide(&file_buf[..len]);
    Ok(Some(PathBuf::from(os_str)))
}

#[cfg(not(windows))]
pub fn pick_local_video_file() -> Result<Option<PathBuf>, String> {
    Err("Native local video picker is only supported on Windows.".to_owned())
}

/// Validates a user-picked video path before sending it to the loopback backend.
pub fn validate_picked_video_path(path: &Path) -> Result<PathBuf, String> {
    let raw = path
        .to_str()
        .ok_or_else(|| "Selected file path is not valid UTF-8.".to_owned())?;
    if raw.is_empty() || raw.len() > MAX_PATH_CHARS {
        return Err("Selected file path length is out of allowed bounds.".to_owned());
    }
    if raw.len() >= 2
        && matches!(raw.as_bytes()[0], b'\\' | b'/')
        && matches!(raw.as_bytes()[1], b'\\' | b'/')
    {
        return Err("UNC network paths and Win32 device prefixes are not allowed.".to_owned());
    }
    if cfg!(windows) {
        let mut chars = raw.chars();
        let is_drive = matches!(chars.next(), Some(c) if c.is_ascii_alphabetic())
            && matches!(chars.next(), Some(':'));
        if !is_drive {
            return Err("Selected video path must start with a local drive letter.".to_owned());
        }
        if raw.chars().skip(2).any(|c| c == ':') {
            return Err("Alternate data stream syntax is not allowed.".to_owned());
        }
    }
    if raw.chars().any(|c| c.is_control()) {
        return Err("Selected file path contains forbidden control characters.".to_owned());
    }
    if !path.is_absolute() {
        return Err("Selected video path must be an absolute local file path.".to_owned());
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.to_ascii_lowercase())
        .unwrap_or_default();
    if !ALLOWED_VIDEO_EXTENSIONS.contains(&ext.as_str()) {
        return Err(format!(
            "Unsupported video extension '.{ext}'. Allowed: .mp4, .mov, .mkv, .avi."
        ));
    }

    // Reject symlinks/junctions anywhere in the ancestor chain.
    let mut current = Some(path);
    while let Some(component) = current {
        let meta = fs::symlink_metadata(component)
            .map_err(|e| format!("Unable to inspect selected video path: {e}"))?;
        if meta.file_type().is_symlink() {
            return Err("Symlinks are not allowed for linked local videos.".to_owned());
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if (meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT) != 0 {
                return Err("Junctions and reparse points are not allowed.".to_owned());
            }
        }
        current = component.parent();
    }

    let meta =
        fs::metadata(path).map_err(|e| format!("Selected video file is not accessible: {e}"))?;
    if !meta.is_file() || meta.len() == 0 {
        return Err("Selected path must be a non-empty regular video file.".to_owned());
    }

    Ok(path.to_path_buf())
}

fn is_valid_uuid(raw: &str) -> bool {
    let parts: Vec<&str> = raw.split('-').collect();
    if parts.len() != 5 {
        return false;
    }
    let expected_lens = [8, 4, 4, 4, 12];
    parts
        .iter()
        .zip(expected_lens.iter())
        .all(|(seg, &len)| seg.len() == len && seg.bytes().all(|b| b.is_ascii_hexdigit()))
}

fn build_loopback_client() -> Result<Client, String> {
    Client::builder()
        .no_proxy()
        .redirect(Policy::none())
        .timeout(LINK_HTTP_TIMEOUT)
        .build()
        .map_err(|e| format!("Failed to initialize loopback HTTP client: {e}"))
}

fn extract_error_detail(body: &str, status: reqwest::StatusCode) -> String {
    let capped = if body.len() > MAX_ERROR_BODY_BYTES {
        let mut end = MAX_ERROR_BODY_BYTES;
        while end > 0 && !body.is_char_boundary(end) {
            end -= 1;
        }
        &body[..end]
    } else {
        body
    };
    if let Ok(val) = serde_json::from_str::<Value>(capped) {
        if let Some(detail) = val.get("detail").and_then(|d| d.as_str()) {
            return detail.to_owned();
        }
    }
    format!("Backend returned HTTP {}", status.as_u16())
}

/// Opens the native picker and links the chosen local video via `POST /api/v1/videos/link`.
pub fn pick_and_link_video(backend: &BackendManager) -> Result<Option<Value>, String> {
    let token = backend.desktop_link_token().ok_or_else(|| {
        "Zero-copy local linking requires the managed desktop backend. Restart FOOTBALL AI from the desktop app.".to_owned()
    })?;
    let Some(picked) = pick_local_video_file()? else {
        return Ok(None);
    };
    let validated = validate_picked_video_path(&picked)?;
    let url = format!("{}/api/v1/videos/link", backend.base_url());
    let client = build_loopback_client()?;
    let body_json = serde_json::to_string(&json!({ "path": validated.to_string_lossy() }))
        .map_err(|e| format!("Failed to encode request: {e}"))?;
    let resp = client
        .post(&url)
        .header("X-FAI-Desktop-Token", token)
        .header("Content-Type", "application/json")
        .body(body_json)
        .send()
        .map_err(|e| format!("Failed to link video with backend: {e}"))?;
    let status = resp.status();
    let body = resp
        .text()
        .map_err(|e| format!("Failed to read backend link response: {e}"))?;
    if !status.is_success() {
        return Err(extract_error_detail(&body, status));
    }
    let parsed: Value =
        serde_json::from_str(&body).map_err(|e| format!("Invalid JSON from backend: {e}"))?;
    Ok(Some(parsed))
}

/// Opens the native picker and relinks an existing linked entry via `PATCH /api/v1/videos/{id}/relink`.
pub fn pick_and_relink_video(
    backend: &BackendManager,
    video_id: &str,
) -> Result<Option<Value>, String> {
    if !is_valid_uuid(video_id) {
        return Err("Invalid video UUID.".to_owned());
    }
    let token = backend.desktop_link_token().ok_or_else(|| {
        "Relinking local videos requires the managed desktop backend. Restart FOOTBALL AI from the desktop app.".to_owned()
    })?;
    let Some(picked) = pick_local_video_file()? else {
        return Ok(None);
    };
    let validated = validate_picked_video_path(&picked)?;
    let url = format!("{}/api/v1/videos/{}/relink", backend.base_url(), video_id);
    let client = build_loopback_client()?;
    let body_json = serde_json::to_string(&json!({ "path": validated.to_string_lossy() }))
        .map_err(|e| format!("Failed to encode request: {e}"))?;
    let resp = client
        .patch(&url)
        .header("X-FAI-Desktop-Token", token)
        .header("Content-Type", "application/json")
        .body(body_json)
        .send()
        .map_err(|e| format!("Failed to relink video with backend: {e}"))?;
    let status = resp.status();
    let body = resp
        .text()
        .map_err(|e| format!("Failed to read backend relink response: {e}"))?;
    if !status.is_success() {
        return Err(extract_error_detail(&body, status));
    }
    let parsed: Value =
        serde_json::from_str(&body).map_err(|e| format!("Invalid JSON from backend: {e}"))?;
    Ok(Some(parsed))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_unc_relative_and_bad_extension_paths() {
        assert!(validate_picked_video_path(Path::new(r"\\server\share\match.mp4")).is_err());
        assert!(validate_picked_video_path(Path::new(r"\\?\C:\match.mp4")).is_err());
        assert!(validate_picked_video_path(Path::new("relative/match.mp4")).is_err());
        assert!(validate_picked_video_path(Path::new(r"C:\tmp\match.exe")).is_err());
        assert!(validate_picked_video_path(Path::new(r"C:\tmp\match.mp4:stream")).is_err());
    }

    #[test]
    fn validates_uuid_strictly() {
        assert!(is_valid_uuid("123e4567-e89b-12d3-a456-426614174000"));
        assert!(!is_valid_uuid("../evil"));
        assert!(!is_valid_uuid("123e4567-e89b-12d3-a456-42661417400g"));
        assert!(!is_valid_uuid("short"));
    }
}
