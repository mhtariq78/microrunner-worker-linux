use serde::Deserialize;
use serde_json::{json, Value};
use tauri::WebviewWindow;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Review {
    pub worker_id: String,
    pub public_csr_pem: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Approve {
    pub worker_id: String,
    pub csr_fingerprint: String,
    pub review_nonce: String,
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Revoke {
    pub worker_id: String,
    pub certificate_fingerprint: String,
}

const UNAVAILABLE: &str = "The local HTTPS enrollment broker is unavailable.";
fn main_window(window: &WebviewWindow) -> Result<(), &'static str> {
    if window.label() != "main" {
        return Err("Native Worker console required.");
    }
    Ok(())
}

#[tauri::command]
pub fn https_admin_enrollment_status(window: WebviewWindow) -> Result<Value, &'static str> {
    main_window(&window)?;
    Ok(json!({"schema":1, "state":"unavailable", "can_manage":false, "devices":[]}))
}
#[tauri::command]
pub fn https_admin_review_csr(window: WebviewWindow, command: Review) -> Result<Value, &'static str> {
    main_window(&window)?;
    if command.worker_id.len() > 128 || command.public_csr_pem.len() > 16384 {
        return Err("Certificate request input exceeds the supported limit.");
    }
    Err(UNAVAILABLE)
}
#[tauri::command]
pub fn https_admin_approve_csr(window: WebviewWindow, command: Approve) -> Result<Value, &'static str> {
    main_window(&window)?;
    if command.worker_id.len() > 128 || !hex(&command.csr_fingerprint) || !hex(&command.review_nonce) {
        return Err("Invalid reviewed certificate request.");
    }
    Err(UNAVAILABLE)
}
#[tauri::command]
pub fn https_admin_revoke_device(window: WebviewWindow, command: Revoke) -> Result<Value, &'static str> {
    main_window(&window)?;
    if command.worker_id.len() > 128 || !hex(&command.certificate_fingerprint) {
        return Err("Invalid certificate fingerprint.");
    }
    Err(UNAVAILABLE)
}
fn hex(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
