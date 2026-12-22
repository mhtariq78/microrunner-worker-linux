//! Ephemeral Debian control-plane rehearsal. No configuration for production exists here.
mod control_health;
mod lab_identity;
mod lab_supervision;
mod podman_claim;
mod kamaji_batch_handoff;
mod live_batch_worker;
#[cfg(test)] mod batch_release_manifest;
mod service_catalog;
mod routed_session;
mod session_handoff;
mod word_artifact;
mod offline_word;
mod runtime_admission;
mod offline_reservation;
mod offline_dispatch;
mod offline_renderer;
#[cfg(test)] mod recipe_versions;
#[cfg(test)] mod recipe_discovery_fixture;
mod artifact_podman;
mod rootless_batch_renderer;
#[cfg(test)] mod service_requirements;
#[cfg(test)] mod agreement_capacity;
#[cfg(test)] mod warm_cache;
#[cfg(test)] mod serving_rehearsal;
use control_health::{CheckIns,ControlHealth};
use microrunner_status_wire::{self as wire,projection::Projection,Status};
use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use reqwest::{blocking::Client, redirect::Policy, Certificate};
use ring::{digest, rand::SystemRandom, signature::{Ed25519KeyPair, KeyPair}};
use serde_json::{json, Value};
use std::{fs, io::{self, Read}, os::unix::fs::OpenOptionsExt, path::Path, thread, time::{Duration, Instant, SystemTime, UNIX_EPOCH}};
use zeroize::Zeroizing;

const PEER: &str = "https://127.0.0.1:18797";
const AUDIENCE: &str = "https://127.0.0.1:18797/worker";

fn error(message: &'static str) -> io::Error { io::Error::other(message) }
fn now() -> io::Result<u64> {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|v| v.as_secs()).map_err(|_| error("Invalid worker clock"))
}
fn hex(value: &str, size: usize) -> bool {
    value.len() == size && value.bytes().all(|v| v.is_ascii_digit() || (b'a'..=b'f').contains(&v))
}
fn worker_id(public: &[u8]) -> String {
    digest::digest(&digest::SHA256, public).as_ref()[..16].iter().map(|b| format!("{b:02x}")).collect()
}
fn canonical(doc: &Value, id: &str, public: &str, action: &str, ts: u64) -> io::Result<String> {
    let nonce = doc["nonce"].as_str().filter(|v| hex(v,48)).ok_or_else(|| error("Invalid enrollment nonce"))?;
    let expires = doc["expires_at"].as_u64().filter(|v| *v > ts && *v <= ts.saturating_add(300))
        .ok_or_else(|| error("Invalid enrollment expiry"))?;
    if !matches!(action,"request"|"poll") || doc != &json!({"version":1,"purpose":"microrunner.worker.enroll",
        "audience":AUDIENCE,"enrollment_id":id,"nonce":nonce,"expires_at":expires,
        "public_key":public,"pairing_mode":"automatic","action":action}) {
        return Err(error("Unexpected enrollment challenge; nothing signed"));
    }
    Ok(doc.to_string())
}
fn post(client: &Client, route: &'static str, data: Value, token: Option<&str>) -> io::Result<Value> {
    let mut req=client.post(format!("{PEER}{route}")).header("Content-Type","application/json").body(data.to_string());
    if let Some(token) = token { req=req.bearer_auth(token); }
    let r=req.send().map_err(|_| io::Error::new(io::ErrorKind::NotConnected,"Offline Kamaji TLS or transport unavailable"))?;
    if r.status().is_server_error() || r.status().as_u16()==429 {
        return Err(io::Error::new(io::ErrorKind::NotConnected,"Offline Kamaji temporarily unavailable"));
    }
    if r.status()!=200 { return Err(io::Error::new(io::ErrorKind::PermissionDenied,"Offline Kamaji declined this request")); }
    let mut data=Zeroizing::new(Vec::new());
    r.take(8193).read_to_end(&mut data).map_err(|_| error("Incomplete response"))?;
    if data.len()>8192 { return Err(error("Response exceeded bound")); }
    serde_json::from_slice(&data).map_err(|_| error("Invalid response"))
}
fn enroll(c:&Client,key:&Ed25519KeyPair,id:&str,public:&str,action:&str) -> io::Result<Value> {
    let challenge=post(c,"/worker/v1/auto/challenge",json!({"public":public,"action":action}),None)?;
    let doc=&challenge["challenge"];
    let seal=challenge["seal"].as_str().filter(|v|hex(v,64)).ok_or_else(|| error("Invalid challenge envelope"))?;
    let proof=canonical(doc,id,public,action,now()?)?;
    post(c,"/worker/v1/auto/prove",json!({"d":doc,"seal":seal,"signature":URL_SAFE_NO_PAD.encode(key.sign(proof.as_bytes()).as_ref())}),None)
}
enum IdentityMode { Ephemeral, Register, Resume, ResumeWatch }
fn publish_state(dir:&Path, status:Status, projection: Option<&Projection>) -> io::Result<()> {
    wire::publish(dir,status)?;
    if let Some(target)=projection { target.publish(status)?; }
    Ok(())
}
fn run(peer:&Path, approve_fixture:bool, mode: IdentityMode, policy: Option<&lab_supervision::Policy>, projection: Option<&Projection>) -> io::Result<()> {
    let dir=peer.canonicalize()?;
    if !dir.file_name().and_then(|v|v.to_str()).is_some_and(|v|v.starts_with("lab-kamaji-debian-")) {
        return Err(error("Refusing a profile without the Debian lab marker"));
    }
    let mut pem=Vec::new();
    fs::File::open(dir.join("lab-ca.pem"))?.take(8193).read_to_end(&mut pem)?;
    if pem.len()>8192 { return Err(error("CA file exceeded bound")); }
    let ca=Certificate::from_pem(&pem).map_err(|_|error("Invalid lab CA"))?;
    let client=Client::builder().timeout(Duration::from_secs(5)).connect_timeout(Duration::from_secs(2))
        .https_only(true).no_proxy().redirect(Policy::none()).tls_built_in_root_certs(false)
        .add_root_certificate(ca).build().map_err(|_|error("Could not initialize lab TLS"))?;
    let key = match mode {
        IdentityMode::Register => lab_identity::create(&dir)?,
        IdentityMode::Resume | IdentityMode::ResumeWatch => {
            publish_state(&dir,Status::Degraded,projection)?;
            lab_identity::read(&dir)?
        }
        IdentityMode::Ephemeral => {
            let doc=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).map_err(|_|error("Could not create disposable worker identity"))?;
            Ed25519KeyPair::from_pkcs8(doc.as_ref()).map_err(|_|error("Invalid generated lab identity"))?
        }
    };
    let public=URL_SAFE_NO_PAD.encode(key.public_key().as_ref());
    let id=worker_id(key.public_key().as_ref());
    let mut linked = if matches!(mode,IdentityMode::Resume | IdentityMode::ResumeWatch) {
        let result=enroll(&client,&key,&id,&public,"poll")?;
        if result["state"]!="linked" || result["id"]!=id {
            return Err(error("Offline enrollment is not resumable; a new lease is not authorized"));
        }
        println!("DEBIAN_LAB_RESUMED_EXISTING_IDENTITY");
        result
    } else {
    let pending=enroll(&client,&key,&id,&public,"request")?;
    if pending["state"]!="pending" || pending["id"]!=id { return Err(error("Expected fresh enrollment pending")); }
    let prior=enroll(&client,&key,&id,&public,"poll")?;
    if prior["state"]!="pending" || prior["id"]!=id { return Err(error("Expected explicit approval gate")); }
    publish_state(&dir,Status::Pending,projection)?;
    println!("DEBIAN_LAB_PENDING_APPROVAL");
    if approve_fixture {
        fs::OpenOptions::new().write(true).create_new(true).mode(0o600)
            .open(dir.join("approve-only-pending.flag"))?;
    }
    let deadline=Instant::now()+Duration::from_secs(25);
    loop {
        if Instant::now()>=deadline { return Err(error("Approval not received within lab window")); }
        let result=enroll(&client,&key,&id,&public,"poll")?;
        match result["state"].as_str() {
            Some("linked") if result["id"]==id => break result,
            Some("pending") if result["id"]==id => thread::sleep(Duration::from_millis(800)),
            _ => return Err(error("Enrollment was not linked")),
        }
    }
    };
    let lease=linked["credential_until"].as_u64().filter(|v| *v > now().unwrap_or(u64::MAX))
        .ok_or_else(||error("Offline lease is not current"))?;
    let Value::String(token) = linked["credential"].take() else { return Err(error("Missing offline credential")); };
    let token=Zeroizing::new(token);
    if token.len()!=43 || !token.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_') {
        return Err(error("Invalid offline credential"));
    }
    let mut health=CheckIns::new_pending();
    health.linked();
    publish_state(&dir,Status::Degraded,projection)?;
    println!("DEBIAN_LAB_LINKED");
    let arch=match std::env::consts::ARCH { "x86_64"=>"amd64", "aarch64"=>"arm64", _=>return Err(error("Unsupported worker architecture")) };
    let watching = matches!(mode, IdentityMode::ResumeWatch);
    let attempts = if policy.is_some() { u64::MAX } else if watching { 9 } else { 2 };
    let mut previous = ControlHealth::Degraded;
    let mut failures = 0u32;
    for i in 1..=attempts {
        if now()? >= lease {
            publish_state(&dir,Status::Degraded,projection)?;
            return Err(error("Offline lease expired"));
        }
        let accepted = post(&client,"/worker/v1/heartbeat",json!({"arch":arch,"runtime_ok":false}),Some(token.as_str()))
            .and_then(|response| if response["state"] == "checking" { Ok(()) } else { Err(error("Unexpected heartbeat state")) });
        let good = accepted.is_ok();
        match accepted {
            Ok(()) => {
                health.accepted(Instant::now());
                failures=0;
                if policy.is_none() { println!("DEBIAN_LAB_HEARTBEAT_ACCEPTED={i}"); }
            }
            Err(err) => {
                health.failed();
                publish_state(&dir,Status::Degraded,projection)?;
                failures=failures.saturating_add(1);
                if !watching || (policy.is_some() && err.kind()!=io::ErrorKind::NotConnected) { return Err(err); }
            }
        }
        let current = health.status(Instant::now());
        if watching {
            publish_state(&dir,if current == ControlHealth::Checking { Status::Checking } else { Status::Degraded },projection)?;
            if current != previous || (!good && policy.is_none()) {
                let label = if current == ControlHealth::Checking {"checking"} else {"degraded"};
                println!("DEBIAN_LAB_WATCH_STATE={label} STEP={i}");
            }
            if policy.is_none() && good && current == ControlHealth::Degraded {
                println!("DEBIAN_LAB_WATCH_ONE_FRESH_CHECK; NOT_RECOVERED");
            }
        }
        previous=current;
        if i<attempts {
            let delay = policy.map_or(Duration::from_secs(2),|p|p.delay(failures));
            thread::sleep(delay.min(Duration::from_secs(lease.saturating_sub(now()?))));
        }
    }
    if health.status(Instant::now()) != ControlHealth::Checking { return Err(error("Fresh check-in was not confirmed")); }
    publish_state(&dir,Status::Checking,projection)?;
    Ok(())
}
fn supervise(peer: &Path, projection: Option<&Projection>) -> io::Result<()> {
    let policy = lab_supervision::Policy::read(peer)?;
    // The process owns no launcher and never provisions or approves a Worker.
    for failures in 1..=u32::MAX {
        match run(peer,false,IdentityMode::ResumeWatch,Some(&policy),projection) {
            Err(e) if e.kind()==io::ErrorKind::NotConnected => {
                if failures==1 { println!("DEBIAN_LAB_SUPERVISOR_WAITING_FOR_PEER"); }
                thread::sleep(policy.delay(failures));
            }
            result => return result,
        }
    }
    Err(error("Offline supervisor retry limit reached"))
}
fn main() {
    let args:Vec<_>=std::env::args_os().skip(1).collect();
    if matches!(args.as_slice(), [cmd] if cmd=="serve-admitted-batch") {
        if let Err(e)=live_batch_worker::serve() {
            eprintln!("KAMAJI_BATCH_HELD: {e}");std::process::exit(1);
        }
        return;
    }
    if matches!(args.as_slice(), [cmd] if cmd=="catalog-plan") {
        match service_catalog::plan_json(){
            Ok(plan)=>println!("{plan}"),
            Err(e)=>{eprintln!("DEBIAN_CATALOG_BLOCKED: {e}");std::process::exit(1);}
        }
        return;
    }
    let result=(|| {
    let dir=Path::new(args.get(1).ok_or_else(||error("Expected the exact private LAB_PEER_DIR"))?);
    if !dir.file_name().and_then(|n|n.to_str()).is_some_and(|n|n.starts_with("lab-kamaji-debian-")) {
        return Err(error("Refusing a profile without the Debian lab marker"));
    }
    let _directory_lease = lab_supervision::lease_directory(dir)?;
    if let [mode,_]=args.as_slice() {
        if mode=="lab-render-next-fixture" { return offline_dispatch::wait_once(dir); }
        if mode=="lab-stage-approved-fixture" || mode=="lab-render-approved-fixture" {
            return offline_dispatch::stage(dir,mode=="lab-render-approved-fixture");
        }
    }
    if matches!(args.as_slice(), [mode,_] if mode=="lab-verify-word-artifact") { return offline_word::verify(dir); }
    match args.as_slice() {
        [mode,dir] if mode=="lab-once" => run(Path::new(dir),false,IdentityMode::Ephemeral,None,None),
        [mode,dir,fixture] if mode=="lab-once" && fixture=="--approve-disposable-fixture" => run(Path::new(dir),true,IdentityMode::Ephemeral,None,None),
        [mode,dir] if mode=="lab-register-resumable" => run(Path::new(dir),false,IdentityMode::Register,None,None),
        [mode,dir,fixture] if mode=="lab-register-resumable" && fixture=="--approve-disposable-fixture" => run(Path::new(dir),true,IdentityMode::Register,None,None),
        [mode,dir] if mode=="lab-resume" => run(Path::new(dir),false,IdentityMode::Resume,None,None),
        [mode,dir] if mode=="lab-watch" => run(Path::new(dir),false,IdentityMode::ResumeWatch,None,None),
        [mode,dir] if mode=="lab-supervise" => supervise(Path::new(dir),None),
        [mode,dir,path,group] if mode=="lab-supervise-projected" => {
            let gid=group.to_str().and_then(|g|g.parse::<u32>().ok()).ok_or_else(||error("Expected the approved status group ID"))?;
            let p=Projection::new(path.into(),unsafe {libc::geteuid()},gid)?;
            supervise(Path::new(dir),Some(&p))
        },
        _ => Err(error("Use a supported lab mode with the exact private LAB_PEER_DIR")),
    }
    })();
    if let Err(e)=result { eprintln!("DEBIAN_LAB_BLOCKED: {e}");std::process::exit(1); }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn closed_challenge_binds_peer_worker_and_action() {
        let valid=json!({"version":1,"purpose":"microrunner.worker.enroll",
            "audience":AUDIENCE,"enrollment_id":"worker","nonce":"e".repeat(48),
            "expires_at":1300,"public_key":"public","pairing_mode":"automatic","action":"poll"});
        assert!(canonical(&valid,"worker","public","poll",1000).unwrap().starts_with("{\"action\":\"poll\","));
        assert!(canonical(&valid,"other","public","poll",1000).is_err());
        assert!(canonical(&valid,"worker","public","request",1000).is_err());
        assert!(canonical(&valid,"worker","public","poll",1300).is_err());
        let mut other=valid;
        other["audience"]=json!("https://other.test/worker");
        assert!(canonical(&other,"worker","public","poll",1000).is_err());
    }
}
