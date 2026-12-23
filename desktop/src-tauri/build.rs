fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["worker_command", "worker_runtime_settings", "worker_virtualization", "worker_tunnel_drafts", "worker_admin_support", "worker_settings", "worker_system_settings", "worker_close_window", "kamaji_enrollment", "https_admin_enrollment_status", "https_admin_review_csr", "https_admin_approve_csr", "https_admin_revoke_device"])
    )).expect("validate Linux Worker IPC permissions");
}
