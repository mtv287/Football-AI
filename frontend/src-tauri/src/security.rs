//! Navigation allowlist and safe rate-limited external HTTPS URL launcher.

use std::net::IpAddr;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use url::{Host, Url};

const MAX_EXTERNAL_URL_LEN: usize = 2048;
const EXTERNAL_OPEN_COOLDOWN: Duration = Duration::from_millis(500);

/// Simple monotonic cooldown preventing script-triggered browser tab spam.
pub struct ExternalOpenLimiter {
    last_open: Mutex<Option<Instant>>,
    cooldown: Duration,
}

impl ExternalOpenLimiter {
    pub fn new() -> Self {
        Self {
            last_open: Mutex::new(None),
            cooldown: EXTERNAL_OPEN_COOLDOWN,
        }
    }

    pub fn allow_now(&self) -> bool {
        let now = Instant::now();
        let mut guard = self
            .last_open
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        if let Some(prev) = *guard {
            if now.duration_since(prev) < self.cooldown {
                return false;
            }
        }
        *guard = Some(now);
        true
    }
}

/// Returns `true` only for the local application origins permitted inside the main WebView.
pub fn is_allowed_app_navigation(url: &Url, dev_mode: bool) -> bool {
    if url.as_str() == "about:blank" {
        return true;
    }
    if !url.username().is_empty() || url.password().is_some() {
        return false;
    }

    let scheme = url.scheme();
    let host = match url.host_str() {
        Some(h) => h.to_ascii_lowercase(),
        None => return false,
    };

    if scheme == "http" && host == "tauri.localhost" && matches!(url.port(), None | Some(80)) {
        return true;
    }
    if scheme == "tauri" && host == "localhost" && url.port().is_none() {
        return true;
    }
    if dev_mode
        && scheme == "http"
        && matches!(host.as_str(), "127.0.0.1" | "localhost")
        && url.port() == Some(3000)
    {
        return true;
    }
    false
}

fn is_disallowed_external_host(host: &Host<&str>) -> bool {
    match host {
        Host::Domain(domain) => {
            let lower = domain.to_ascii_lowercase();
            lower.is_empty()
                || lower == "localhost"
                || lower.ends_with(".localhost")
                || lower.ends_with(".local")
        }
        Host::Ipv4(v4) => {
            v4.is_loopback()
                || v4.is_private()
                || v4.is_link_local()
                || v4.is_unspecified()
                || v4.is_broadcast()
                || v4.is_multicast()
        }
        Host::Ipv6(v6) => {
            v6.is_loopback()
                || v6.is_unspecified()
                || v6.is_multicast()
                || v6.is_unique_local()
                || v6.is_unicast_link_local()
                || v6
                    .to_ipv4_mapped()
                    .is_some_and(|v4| is_disallowed_external_host(&Host::Ipv4(v4)))
        }
    }
}

/// Validates an external citation/source URL strictly to public ASCII HTTPS (port 443,
/// no credentials, no local/private hosts, no control/BiDi/whitespace characters).
pub fn validate_external_https_url(url: &Url) -> Option<String> {
    if url.scheme() != "https" {
        return None;
    }
    if !url.username().is_empty() || url.password().is_some() {
        return None;
    }
    if !matches!(url.port(), None | Some(443)) {
        return None;
    }
    let host = url.host()?;
    if is_disallowed_external_host(&host) {
        return None;
    }
    if let Host::Domain(d) = host {
        if d.parse::<IpAddr>().is_ok() {
            return None;
        }
    }
    let serialized = url.as_str();
    if serialized.len() > MAX_EXTERNAL_URL_LEN {
        return None;
    }
    if !serialized.is_ascii()
        || serialized
            .chars()
            .any(|c| c.is_control() || c.is_whitespace() || c == '"' || c == '\'')
    {
        return None;
    }
    Some(serialized.to_owned())
}

/// Opens a validated public `https://` URL in the OS default browser without invoking a shell.
pub fn open_external_https_url(url: &Url, limiter: &ExternalOpenLimiter) -> Result<(), String> {
    let safe_url = validate_external_https_url(url)
        .ok_or_else(|| "Blocked non-HTTPS or unsafe external URL".to_owned())?;
    if !limiter.allow_now() {
        return Err("Rate-limited external browser open".to_owned());
    }

    #[cfg(windows)]
    {
        open_url_windows(&safe_url)
    }

    #[cfg(not(windows))]
    {
        let _ = safe_url;
        Err("External OS browser opening is implemented for Windows targets".to_owned())
    }
}

#[cfg(windows)]
fn open_url_windows(safe_https_url: &str) -> Result<(), String> {
    use std::iter::once;
    use std::ptr::null;
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

    // Defense-in-depth: never pass anything without an explicit https:// prefix to ShellExecuteW.
    if !safe_https_url.starts_with("https://") || safe_https_url.contains('\0') {
        return Err("Refused non-HTTPS URL for OS shell open".to_owned());
    }

    let operation: Vec<u16> = "open".encode_utf16().chain(once(0)).collect();
    let target: Vec<u16> = safe_https_url.encode_utf16().chain(once(0)).collect();

    // SAFETY: Both pointers reference NUL-terminated UTF-16 buffers valid for the call duration;
    // `safe_https_url` has been validated as a strict ASCII public `https://` URL.
    let result = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            operation.as_ptr(),
            target.as_ptr(),
            null(),
            null(),
            SW_SHOWNORMAL,
        )
    };
    if (result as isize) <= 32 {
        return Err(format!(
            "ShellExecuteW failed with code {}",
            result as isize
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allows_only_expected_app_origins() {
        let tauri_win = Url::parse("http://tauri.localhost/matches/detail?id=1").unwrap();
        let tauri_unix = Url::parse("tauri://localhost/videos").unwrap();
        let dev_local = Url::parse("http://127.0.0.1:3000/chat").unwrap();
        let external = Url::parse("https://github.com/openfootball/football.json").unwrap();
        let evil_port = Url::parse("http://127.0.0.1:8000/docs").unwrap();
        let creds = Url::parse("http://user:pass@tauri.localhost/").unwrap();
        let file_url = Url::parse("file:///C:/Windows/System32/cmd.exe").unwrap();

        assert!(is_allowed_app_navigation(&tauri_win, false));
        assert!(is_allowed_app_navigation(&tauri_unix, false));
        assert!(!is_allowed_app_navigation(&dev_local, false));
        assert!(is_allowed_app_navigation(&dev_local, true));
        assert!(!is_allowed_app_navigation(&external, true));
        assert!(!is_allowed_app_navigation(&evil_port, true));
        assert!(!is_allowed_app_navigation(&creds, true));
        assert!(!is_allowed_app_navigation(&file_url, true));
        assert!(is_allowed_app_navigation(
            &Url::parse("about:blank").unwrap(),
            false
        ));
    }

    #[test]
    fn validates_external_https_urls_strictly() {
        let ok = Url::parse("https://github.com/statsbomb/open-data").unwrap();
        assert_eq!(
            validate_external_https_url(&ok).as_deref(),
            Some("https://github.com/statsbomb/open-data")
        );

        let rejected = [
            "http://example.com",
            "file:///C:/Windows/win.ini",
            "javascript:alert(1)",
            "https://user:pass@example.com",
            "https://example.com:8443/path",
            "https://127.0.0.1/admin",
            "https://localhost/admin",
            "https://192.168.1.1/router",
            "https://10.0.0.1/internal",
            "https://[::1]/local",
            "mailto:test@example.com",
        ];
        for raw in rejected {
            let parsed = Url::parse(raw).unwrap();
            assert!(
                validate_external_https_url(&parsed).is_none(),
                "expected rejection for {raw}"
            );
        }
    }

    #[test]
    fn external_open_limiter_throttles_rapid_bursts() {
        let limiter = ExternalOpenLimiter::new();
        assert!(limiter.allow_now());
        assert!(!limiter.allow_now());
    }
}
