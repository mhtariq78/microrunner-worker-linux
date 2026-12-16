use microrunner_linux::{runtime_snapshot,sense,worker_snapshot};
use serde::Deserialize;
use serde_json::Value;
use tauri::{WebviewUrl, WebviewWindowBuilder};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct ReadCommand { action: String }

#[tauri::command]
fn worker_command(window: tauri::WebviewWindow, command: ReadCommand) -> Result<Value, &'static str> {
    if window.label() != "main" || !matches!(command.action.as_str(), "snapshot" | "refresh" | "refresh_job_history") {
        return Err("Linux Worker action unavailable.");
    }
    serde_json::from_str(&worker_snapshot(&sense::collect())).map_err(|_| "Local status is unavailable.")
}

#[tauri::command]
fn worker_runtime_settings(window: tauri::WebviewWindow, command: ReadCommand) -> Result<Value, &'static str> {
    if window.label() != "main" || command.action != "snapshot" { return Err("Runtime action unavailable."); }
    serde_json::from_str(&runtime_snapshot(&sense::collect())).map_err(|_| "Local runtime status is unavailable.")
}

fn main() {
    let kiosk = std::env::args().skip(1).any(|a| a == "--kiosk");
    tauri::Builder::default()
        .setup(move |app| {
            WebviewWindowBuilder::new(app,"main",WebviewUrl::App("index.html".into()))
                .title("MicroRunner-Linux").inner_size(900.,630.).min_inner_size(640.,475.)
                .fullscreen(kiosk).devtools(false)
                .on_new_window(|_,_| tauri::webview::NewWindowResponse::Deny)
                .on_navigation(|url| url.scheme()=="tauri" && url.host_str()==Some("localhost")
                    && url.port().is_none() && url.username().is_empty() && url.password().is_none()
                    && matches!(url.path(),"/"|"/index.html"))
                .build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![worker_command, worker_runtime_settings])
        .run(tauri::generate_context!())
        .expect("MicroRunner-Linux graphical console could not start");
}
