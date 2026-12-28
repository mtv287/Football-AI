mod backend;
mod media_picker;
mod runtimes;
mod security;
pub mod updater;
#[cfg(windows)]
mod win_job;

use std::path::PathBuf;
use std::sync::Arc;

use tauri::webview::NewWindowResponse;
use tauri::window::Color;
use tauri::{AppHandle, RunEvent, WebviewUrl, WebviewWindowBuilder};

use crate::backend::{
    BackendManager, BackendStatusSnapshot, DEFAULT_BACKEND_HOST, DEFAULT_BACKEND_PORT,
};
use crate::runtimes::{RuntimeCheckReport, RuntimeId, RuntimeManager};
use crate::security::{is_allowed_app_navigation, open_external_https_url, ExternalOpenLimiter};
use crate::updater::{ApplyUpdateRequest, UpdateManager};

#[tauri::command]
fn get_backend_status(state: tauri::State<'_, Arc<BackendManager>>) -> BackendStatusSnapshot {
    state.status_snapshot()
}

#[tauri::command]
async fn check_runtimes() -> Result<RuntimeCheckReport, String> {
    tauri::async_runtime::spawn_blocking(runtimes::check_runtimes)
        .await
        .map_err(|e| format!("Runtime check task failed: {e}"))
}

#[tauri::command]
async fn install_runtime(
    app: AppHandle,
    runtime_mgr: tauri::State<'_, Arc<RuntimeManager>>,
    backend_mgr: tauri::State<'_, Arc<BackendManager>>,
    id: RuntimeId,
) -> Result<RuntimeCheckReport, String> {
    let mgr = Arc::clone(runtime_mgr.inner());
    let bck = Arc::clone(backend_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || runtimes::install_runtime(&app, &mgr, &bck, id))
        .await
        .map_err(|e| format!("Runtime install task failed: {e}"))?
}

#[tauri::command]
fn open_runtime_folder(
    id: RuntimeId,
    limiter: tauri::State<'_, Arc<ExternalOpenLimiter>>,
) -> Result<(), String> {
    runtimes::open_runtime_folder(id, limiter.inner())
}

#[tauri::command]
async fn start_backend(
    state: tauri::State<'_, Arc<BackendManager>>,
) -> Result<BackendStatusSnapshot, String> {
    let backend = Arc::clone(state.inner());
    tauri::async_runtime::spawn_blocking(move || backend.start_or_attach())
        .await
        .map_err(|e| format!("Backend start task failed: {e}"))?
}

#[tauri::command]
async fn start_ollama() -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(runtimes::start_ollama_service)
        .await
        .map_err(|e| format!("Ollama start task failed: {e}"))?
}

#[tauri::command]
async fn apply_app_update(
    app: AppHandle,
    update_mgr: tauri::State<'_, Arc<UpdateManager>>,
    backend_mgr: tauri::State<'_, Arc<BackendManager>>,
    runtime_mgr: tauri::State<'_, Arc<RuntimeManager>>,
    request: ApplyUpdateRequest,
) -> Result<(), String> {
    let upd = Arc::clone(update_mgr.inner());
    let bck = Arc::clone(backend_mgr.inner());
    let rtm = Arc::clone(runtime_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        updater::apply_app_update_blocking(&app, &upd, &bck, &rtm, request)
    })
    .await
    .map_err(|e| format!("Update task failed: {e}"))?
}

#[tauri::command]
async fn pick_and_link_video(
    backend_mgr: tauri::State<'_, Arc<BackendManager>>,
) -> Result<Option<serde_json::Value>, String> {
    let bck = Arc::clone(backend_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || media_picker::pick_and_link_video(&bck))
        .await
        .map_err(|e| format!("Video link task failed: {e}"))?
}

#[tauri::command]
async fn pick_and_relink_video(
    backend_mgr: tauri::State<'_, Arc<BackendManager>>,
    video_id: String,
) -> Result<Option<serde_json::Value>, String> {
    let bck = Arc::clone(backend_mgr.inner());
    tauri::async_runtime::spawn_blocking(move || {
        media_picker::pick_and_relink_video(&bck, &video_id)
    })
    .await
    .map_err(|e| format!("Video relink task failed: {e}"))?
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    updater::cleanup_stale_update_artifacts();
    let backend = Arc::new(BackendManager::new(
        DEFAULT_BACKEND_HOST,
        DEFAULT_BACKEND_PORT,
    ));
    let runtime_mgr = Arc::new(RuntimeManager::new());
    let update_mgr = Arc::new(UpdateManager::new());

    let backend_for_setup = Arc::clone(&backend);
    let backend_for_exit = Arc::clone(&backend);
    let runtime_mgr_for_exit = Arc::clone(&runtime_mgr);
    let open_limiter = Arc::new(ExternalOpenLimiter::new());
    let open_limiter_for_window = Arc::clone(&open_limiter);
    let dev_mode = cfg!(debug_assertions);

    let app = tauri::Builder::default()
        .manage(backend)
        .manage(runtime_mgr)
        .manage(update_mgr)
        .manage(open_limiter)
        .invoke_handler(tauri::generate_handler![
            get_backend_status,
            check_runtimes,
            install_runtime,
            open_runtime_folder,
            start_backend,
            start_ollama,
            apply_app_update,
            pick_and_link_video,
            pick_and_relink_video
        ])
        .setup(move |app| {
            // Try attaching to an already-running local FastAPI instance or spawning the managed
            // backend when backend/.venv exists. If runtimes are missing, open /runtimes/ cleanly
            // instead of blocking startup with a Win32 error modal.
            let backend_ready = backend_for_setup.start_or_attach().is_ok();
            let model_ready = runtimes::is_yolo_model_present_for_startup(None);
            let initial_route = if backend_ready && model_ready {
                PathBuf::from("/")
            } else {
                PathBuf::from("/runtimes/")
            };

            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App(initial_route))
                .title("FOOTBALL AI · Tactical Analytics Studio")
                .inner_size(1440.0, 900.0)
                .min_inner_size(1024.0, 680.0)
                .resizable(true)
                .decorations(false)
                .background_color(Color(5, 5, 7, 255))
                .on_navigation(move |url| {
                    // Strictly keep top-level WebView navigation inside local app origins;
                    // never auto-launch the OS browser from script-triggered redirects.
                    is_allowed_app_navigation(url, dev_mode)
                })
                .on_new_window(move |url, _features| {
                    // Citation/source links use target="_blank" rel="noopener noreferrer":
                    // open validated public https:// URLs in the OS browser and deny popups.
                    let _ = open_external_https_url(&url, &open_limiter_for_window);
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
            runtime_mgr_for_exit.shutdown();
            backend_for_exit.shutdown();
        }
    });
}
