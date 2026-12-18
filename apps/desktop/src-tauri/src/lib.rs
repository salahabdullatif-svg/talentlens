//! TalentLens desktop shell.
//!
//! Owns the engine sidecar: generates a per-launch session token, starts the engine,
//! sends it the handshake over stdin (never argv or environment), learns its port from
//! the first stdout line, and hands `{url, token}` to the UI through `engine_info`.
//! Closing the engine's stdin (on exit or crash of this process) stops the engine.
//!
//! Updates: the updater plugin is registered only when the build carries an updater
//! configuration (public key and endpoint, added by the release workflow; ADR-051). Local and
//! CI test builds have none, so they never contact an update server.

mod sidecar;

use sidecar::{EngineInfo, EngineState};
use tauri::{Manager, RunEvent};

#[tauri::command]
async fn engine_info(state: tauri::State<'_, EngineState>) -> Result<EngineInfo, String> {
    state.wait_ready(std::time::Duration::from_secs(30)).await
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_process::init())
        .manage(EngineState::default())
        .invoke_handler(tauri::generate_handler![engine_info])
        .setup(|app| {
            if app.config().plugins.0.contains_key("updater") {
                app.handle()
                    .plugin(tauri_plugin_updater::Builder::new().build())?;
            }
            let data_dir = app.path().app_data_dir()?;
            let handle = app.handle().clone();
            // Start off the main thread so the window appears immediately.
            std::thread::spawn(move || {
                let state = handle.state::<EngineState>();
                if let Err(err) = state.start(&data_dir) {
                    eprintln!("[talentlens] engine failed to start: {err}");
                    state.fail(err);
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building TalentLens");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            handle.state::<EngineState>().stop();
        }
    });
}
