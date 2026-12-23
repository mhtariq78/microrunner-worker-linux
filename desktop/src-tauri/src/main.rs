mod kamaji_enrollment;
mod https_admin_enrollment;
mod local_profile;
mod portable_profile;
mod window_layout;
use tauri::Manager;

#[tauri::command]
fn worker_settings(window: tauri::WebviewWindow, command: local_profile::Command) -> Result<Value, String> {
    if window.label() != "main" { return Err("Settings are unavailable in this window.".into()); }
    let path=window.path().app_config_dir().map_err(|_| "No private Worker settings path.")?;
    if !matches!(&command, local_profile::Command::Snapshot {}) {
        std::fs::create_dir_all(&path).map_err(|_| "Could not prepare the Worker settings directory.")?;
    }
    local_profile::run(&path.join("private-profile"), command)
}
use microrunner_linux::{runtime_snapshot,sense,worker_snapshot_for_viewer};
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
    serde_json::from_str(&worker_snapshot_for_viewer(&sense::collect())).map_err(|_| "Local status is unavailable.")
}

#[tauri::command]
fn worker_runtime_settings(window: tauri::WebviewWindow, command: ReadCommand) -> Result<Value, &'static str> {
    if window.label() != "main" || command.action != "snapshot" { return Err("Runtime action unavailable."); }
    serde_json::from_str(&runtime_snapshot(&sense::collect())).map_err(|_| "Local runtime status is unavailable.")
}


#[derive(Deserialize,serde::Serialize)]
#[serde(deny_unknown_fields)]
struct VirtualizationAllocation {vcpu:u32,ram_mib:u32,disk_gib:u32,use_kvm:bool,graphics_3d:bool}
#[derive(Deserialize,serde::Serialize)]
#[serde(deny_unknown_fields)]
struct VirtualizationCommand {
    action:String,mode:String,
    #[serde(skip_serializing_if="Option::is_none")] expected:Option<bool>,
    #[serde(skip_serializing_if="Option::is_none")] expected_revision:Option<u64>,
    #[serde(skip_serializing_if="Option::is_none")] allocation:Option<VirtualizationAllocation>,
}
#[tauri::command]
async fn worker_virtualization(window:tauri::WebviewWindow,command:VirtualizationCommand)->Result<Value,&'static str>{
    let valid=matches!((command.mode.as_str(),command.expected,command.expected_revision,command.allocation.is_some()),
       ("status"|"settings_status",None,None,false)|("enable"|"disable",Some(_),None,false)|("settings_save",None,Some(_),true));
    if window.label()!="main"||command.action!="virtualization"||!valid{
        return Err("Invalid virtualization preference.");
    }
    tauri::async_runtime::spawn_blocking(move || {
        use std::{io::{Read,Write,BufRead,BufReader},net::Shutdown,os::unix::net::UnixStream,time::Duration};
        let unavailable="Dedicated VM setup control is unavailable.";
        let mut wire=serde_json::to_vec(&command).map_err(|_|unavailable)?;wire.push(b'\n');
        let mut socket=UnixStream::connect("/run/microrunner-virtualization-local.sock").or_else(|_|UnixStream::connect("/run/microrunner-virtualization-native.sock")).map_err(|_|unavailable)?;
        socket.set_read_timeout(Some(Duration::from_secs(12))).map_err(|_|unavailable)?;
        socket.set_write_timeout(Some(Duration::from_secs(3))).map_err(|_|unavailable)?;
        socket.write_all(&wire).map_err(|_|unavailable)?;socket.shutdown(Shutdown::Write).map_err(|_|unavailable)?;
        let mut output=Vec::new();BufReader::new(socket.take(4097)).read_until(b'\n',&mut output).map_err(|_|unavailable)?;
        if output.len()>4096||!output.ends_with(b"\n"){return Err(unavailable)}
        serde_json::from_slice(&output).map_err(|_|unavailable)
    }).await.map_err(|_|"Dedicated VM setup control is unavailable.")?
}


#[derive(Deserialize,serde::Serialize)]
#[serde(deny_unknown_fields)]
struct TunnelDraftChannel {name:String,service:String,url:String}
#[derive(Deserialize,serde::Serialize)]
#[serde(deny_unknown_fields)]
struct TunnelDraftCommand {
    action:String, mode:String,
    #[serde(skip_serializing_if="Option::is_none")] expected_revision:Option<u64>,
    #[serde(skip_serializing_if="Option::is_none")] profile_id:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] provider:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] description:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] endpoint:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] provider_entry:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] channels:Option<Vec<TunnelDraftChannel>>,
}
#[tauri::command]
async fn worker_tunnel_drafts(window:tauri::WebviewWindow,command:TunnelDraftCommand)->Result<Value,&'static str>{
    if window.label()!="main"||command.action!="tunnel-drafts"||!matches!(command.mode.as_str(),"status"|"save"|"channels"|"remove"){
        return Err("Invalid tunnel draft operation.");
    }
    tauri::async_runtime::spawn_blocking(move || {
        use std::{io::{Read,Write,BufRead,BufReader},net::Shutdown,os::unix::net::UnixStream,time::Duration};
        let unavailable="Protected tunnel drafts unavailable.";
        let mut wire=serde_json::to_vec(&command).map_err(|_|unavailable)?;
        if wire.len()>32000{return Err("Tunnel draft request too large.")}
        wire.push(b'\n');
        let mut socket=UnixStream::connect("/run/microrunner-tunnel-drafts-local.sock")
            .or_else(|_|UnixStream::connect("/run/microrunner-tunnel-drafts-native.sock")).map_err(|_|unavailable)?;
        socket.set_read_timeout(Some(Duration::from_secs(10))).map_err(|_|unavailable)?;
        socket.set_write_timeout(Some(Duration::from_secs(3))).map_err(|_|unavailable)?;
        socket.write_all(&wire).map_err(|_|unavailable)?;
        socket.shutdown(Shutdown::Write).map_err(|_|unavailable)?;
        let mut out=Vec::new();BufReader::new(socket.take(262145)).read_until(b'\n',&mut out).map_err(|_|unavailable)?;
        if out.len()>262144||!out.ends_with(b"\n"){return Err(unavailable)}
        serde_json::from_slice(&out).map_err(|_|unavailable)
    }).await.map_err(|_|"Protected tunnel drafts unavailable.")?
}

#[derive(Deserialize,serde::Serialize)]
#[serde(deny_unknown_fields)]
struct SupportCommand {
    action:String, mode:String,
    #[serde(skip_serializing_if="Option::is_none")] role:Option<String>,
    #[serde(skip_serializing_if="Option::is_none")] confirmed:Option<bool>,
    #[serde(skip_serializing_if="Option::is_none")] session:Option<String>,
}
#[tauri::command]
async fn worker_admin_support(window:tauri::WebviewWindow,command:SupportCommand)->Result<Value,&'static str>{
    let valid=match (command.mode.as_str(),command.role.as_deref(),command.confirmed,command.session.as_deref()){
       ("status",None,None,None)=>true,
       ("pair",Some("viewer"|"admin"|"ssh"),Some(true),None)=>true,
       ("cancel",None,None,Some(id))=>id.len()==32&&id.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b)),
       _=>false
    };
    if window.label()!="main"||command.action!="admin-support"||!valid{return Err("Invalid support operation.")}
    tauri::async_runtime::spawn_blocking(move || {
        use std::{io::{Read,Write,BufRead,BufReader},net::Shutdown,os::unix::net::UnixStream,time::Duration};
        let unavailable="Protected Admin Support unavailable.";
        let mut wire=serde_json::to_vec(&command).map_err(|_|unavailable)?;wire.push(b'\n');
        let mut socket=UnixStream::connect("/run/microrunner-admin-support-native.sock").map_err(|_|unavailable)?;
        socket.set_read_timeout(Some(Duration::from_secs(16))).map_err(|_|unavailable)?;
        socket.set_write_timeout(Some(Duration::from_secs(3))).map_err(|_|unavailable)?;
        socket.write_all(&wire).map_err(|_|unavailable)?;socket.shutdown(Shutdown::Write).map_err(|_|unavailable)?;
        let mut out=Vec::new();BufReader::new(socket.take(65537)).read_until(b'\n',&mut out).map_err(|_|unavailable)?;
        if out.len()>65536||!out.ends_with(b"\n"){return Err(unavailable)}
        serde_json::from_slice(&out).map_err(|_|unavailable)
    }).await.map_err(|_|"Protected Admin Support unavailable.")?
}

#[tauri::command]
fn worker_system_settings(window: tauri::WebviewWindow, command: ReadCommand) -> Result<Value, &'static str> {
    if window.label() != "main" || command.action != "snapshot" {
        return Err("Debian system settings action unavailable.");
    }
    let host = sense::collect();
    let system: Value = serde_json::from_str(&microrunner_linux::system_snapshot(&host))
        .map_err(|_| "Local system status is unavailable.")?;
    let setup: Value = serde_json::from_str(&microrunner_linux::setup::snapshot(&host))
        .map_err(|_| "Local setup guidance is unavailable.")?;
    let runtime: Value = serde_json::from_str(&runtime_snapshot(&host))
        .map_err(|_| "Local runtime status is unavailable.")?;
    Ok(serde_json::json!({"system": system, "setup": setup, "runtime": runtime}))
}

#[tauri::command]
fn worker_close_window(window: tauri::WebviewWindow) -> Result<(), &'static str> {
    if window.label() != "main" { return Err("Close is unavailable in this window."); }
    window.close().map_err(|_| "Could not close the Worker window.")
}

fn main() {
    let kiosk = std::env::args().skip(1).any(|a| a == "--kiosk" || a == "--fullscreen");
    tauri::Builder::default()
        .setup(move |app| {
            let (width, height) = app.primary_monitor().ok().flatten().map(|monitor| {
                let scale = monitor.scale_factor();
                let size = monitor.size();
                window_layout::initial_size(f64::from(size.width)/scale, f64::from(size.height)/scale)
            }).unwrap_or((750.0, 550.0));
            let builder = WebviewWindowBuilder::new(app,"main",WebviewUrl::App("index.html".into()))
                .title("MicroRunner-Linux").inner_size(width,height).min_inner_size(width.min(380.0),height.min(290.0))
                .devtools(false)
                .on_new_window(|_,_| tauri::webview::NewWindowResponse::Deny)
                .on_navigation(|url| url.scheme()=="tauri" && url.host_str()==Some("localhost")
                    && url.port().is_none() && url.username().is_empty() && url.password().is_none()
                    && matches!(url.path(),"/"|"/index.html"));
            if kiosk {
                builder.fullscreen(true).build()?;
            } else {
                builder.center().build()?;
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![worker_command, worker_runtime_settings, worker_virtualization, worker_tunnel_drafts, worker_admin_support, worker_settings, worker_system_settings, worker_close_window, kamaji_enrollment::kamaji_enrollment, https_admin_enrollment::https_admin_enrollment_status, https_admin_enrollment::https_admin_review_csr, https_admin_enrollment::https_admin_approve_csr, https_admin_enrollment::https_admin_revoke_device])
        .run(tauri::generate_context!())
        .expect("MicroRunner-Linux graphical console could not start");
}
