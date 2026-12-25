mod backend;
mod security;
#[cfg(windows)]
mod win_job;

use std::path::PathBuf;
use std::sync::Arc;

use tauri::webview::NewWindowResponse;
use tauri::window::Color;
use tauri::{RunEvent, WebviewUrl, WebviewWindowBuilder};

use crate::backend::{
    BackendManager, BackendStatusSnapshot, DEFAULT_BACKEND_HOST, DEFAULT_BACKEND_PORT,
};
use crate::security::{is_allowed_app_navigation, open_external_https_url, ExternalOpenLimiter};

#[tauri::command]
fn get_backend_status(state: tauri::State<'_, Arc<BackendManager>>) -> BackendStatusSnapshot {
    state.status_snapshot()
}

#[cfg(windows)]
fn show_startup_error_dialog(message: &str) {
    use std::iter::once;
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};

    let clean_msg = message.replace('\0', " ");
    let title: Vec<u16> = "FOOTBALL AI — Backend Startup Error"
        .encode_utf16()
        .chain(once(0))
        .collect();
    let body: Vec<u16> = clean_msg.encode_utf16().chain(once(0)).collect();

    // SAFETY: Both pointers reference valid NUL-terminated UTF-16 strings for the duration of the call.
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            body.as_ptr(),
            title.as_ptr(),
            MB_OK | MB_ICONERROR,
        );
    }
}

#[cfg(not(windows))]
fn show_startup_error_dialog(message: &str) {
    eprintln!("FOOTBALL AI backend startup error: {message}");
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let backend = Arc::new(BackendManager::new(
        DEFAULT_BACKEND_HOST,
        DEFAULT_BACKEND_PORT,
    ));
    let backend_for_setup = Arc::clone(&backend);
    let backend_for_exit = Arc::clone(&backend);
    let open_limiter = Arc::new(ExternalOpenLimiter::new());
    let dev_mode = cfg!(debug_assertions);

    let app = tauri::Builder::default()
        .manage(backend)
        .invoke_handler(tauri::generate_handler![get_backend_status])
        .setup(move |app| {
            // Attach to an already-running local FastAPI instance or spawn & wait for our managed
            // backend before showing the window so initial telemetry paints without transient errors.
            if let Err(err) = backend_for_setup.start_or_attach() {
                show_startup_error_dialog(&err);
            }

            let window =
                WebviewWindowBuilder::new(app, "main", WebviewUrl::App(PathBuf::from("/")))
                    .title("FOOTBALL AI · Tactical Analytics Studio")
                    .inner_size(1440.0, 900.0)
                    .min_inner_size(1024.0, 680.0)
                    .resizable(true)
                    .background_color(Color(5, 5, 7, 255))
                    .on_navigation(move |url| {
                        // Strictly keep top-level WebView navigation inside local app origins;
                        // never auto-launch the OS browser from script-triggered redirects.
                        is_allowed_app_navigation(url, dev_mode)
                    })
                    .on_new_window(move |url, _features| {
                        // Citation/source links use target="_blank" rel="noopener noreferrer":
                        // open validated public https:// URLs in the OS browser and deny popups.
                        let _ = open_external_https_url(&url, &open_limiter);
                        NewWindowResponse::Deny
                    })
                    .build()?;

            let _ = window.show();
            let _ = window.set_focus();
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building FOOTBALL AI desktop application");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            backend_for_exit.shutdown();
        }
    });
}
