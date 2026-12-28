// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if let Some(code) = football_ai_desktop_lib::updater::maybe_run_apply_mode() {
        std::process::exit(code);
    }
    football_ai_desktop_lib::run();
}
