fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["worker_command", "worker_runtime_settings"])
    )).expect("validate Linux Worker IPC permissions");
}
