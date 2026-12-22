//! Offline claim-to-spool entry point for two pinned test payloads.
//! Runs no process, contacts no network and emits no production eligibility.
use crate::{
    offline_reservation::{reserve,Blocked},podman_claim::{self,Context,Scope},runtime_admission::{AdmissionMode,Evidence,Inputs,Lane},
    error,now,
};
use ring::digest;
use serde::Deserialize;
use std::{fs::{File,OpenOptions},io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::Path};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct LabProfile {
    mode:String, fixture:String, confirmed_at:u64, eligible_until:u64,
    worker:String, build:String, nonce:String, public_key:String, manifest:String, release:String,
}

// Test opt-in is private local fixture consent, not Worker qualification or
// a substitute for independently supplied production authorization.
pub(crate) fn stage(dir:&Path,render:bool)->io::Result<()> { run(dir,render,false) }

pub(crate) fn wait_once(dir:&Path)->io::Result<()> { run(dir,true,true) }

fn wait_for_claim(s: &Path, duration: std::time::Duration, mut permitted: impl FnMut() -> io::Result<bool>) -> io::Result<()> {
    let end=std::time::Instant::now()+duration;
    loop {
        if !permitted()? || std::time::Instant::now()>=end {
            return Err(io::Error::new(io::ErrorKind::TimedOut,"No admitted offline claim before the wait expired"));
        }
        match std::fs::symlink_metadata(s) {
            Ok(meta) if meta.is_file() => return Ok(()),
            Ok(_) => return Err(error("Offline claim entry is not a regular file")),
            Err(e) if e.kind()==io::ErrorKind::NotFound => {},
            Err(e) => return Err(e),
        }
        std::thread::sleep(std::time::Duration::from_millis(50));
    }
}

fn run(dir:&Path,render:bool,wait:bool)->io::Result<()> {
    let uid=unsafe {libc::geteuid()};
    let root=dir.canonicalize()?;
    if uid==0 || root!=dir || !root.file_name().and_then(|n|n.to_str())
        .is_some_and(|n|n.starts_with("lab-kamaji-debian-")) {
        return Err(error("Expected the exact non-root offline spool path"));
    }
    let d=std::fs::metadata(&root)?;
    if !d.is_dir() || d.uid()!=uid || d.mode()&0o777!=0o700 {
        return Err(error("Offline spool must be private"));
    }
    let safe_read=|name:&str, max:usize|->io::Result<Vec<u8>>{
        let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC)
            .open(root.join(name))?;
        let m=file.metadata()?;
        if !m.is_file() || m.uid()!=uid || m.mode()&0o777!=0o600 || m.nlink()!=1 || m.len()>max as u64 {
            return Err(error("Untrusted offline spool input"));
        }
        let mut body=Vec::new();
        file.take(max as u64+1).read_to_end(&mut body)?;
        if body.len()>max {return Err(error("Offline spool input exceeded limit"));}
        Ok(body)
    };
    let policy:LabProfile=serde_json::from_slice(&safe_read("local-fixture-opt-in.json",4096)?)
        .map_err(|_|error("Invalid private fixture opt-in"))?;
    let at=now()?;
    let Some((service,variant,length,want,out))=fixture(&policy.fixture) else {
        return Err(error("Unknown offline fixture"));
    };
    if policy.mode!="offline-fixture" || policy.confirmed_at>at ||
        policy.eligible_until<=at || policy.eligible_until>policy.confirmed_at.saturating_add(60) {
        return Err(error("Offline fixture opt-in is absent, stale or has the wrong environment"));
    }
    let key=parse_key(&policy.public_key)?;
    let scope=Scope{service,variant,manifest_sha256:&policy.manifest,release_sha256:&policy.release};
    let c=Context{worker:&policy.worker,build:&policy.build,nonce:&policy.nonce,current_unix_seconds:at,
        kamaji_public_key:&key,scopes:&[scope]};
    // One explicitly requested lab wait; privilege, scope and short-lived
    // local opt-in are checked before the process waits for an atomic inbox file.
    if wait {
        wait_for_claim(&root.join("signed-offline-claim.json"), std::time::Duration::from_secs(8),
            || Ok(now()? < policy.eligible_until))?;
    }
    let signed=safe_read("signed-offline-claim.json",8192)?;
    let c=Context{current_unix_seconds:now()?,..c};
    let claim=podman_claim::verify(&signed,&c).map_err(|_|error("Offline signed claim rejected"))?
        .ok_or_else(||error("No fixture in claim"))?;
    if claim.input.len()!=length || !same_digest(&claim.input,want) {
        return Err(error("Only the exact reviewed synthetic payload can be staged"));
    }
    let lane=Lane{service,variant,worker:&policy.worker,build:&policy.build,
        runtime_manifest:&policy.manifest,release:&policy.release};
    let mode=AdmissionMode::OfflineFixture;
    let proof=Evidence{lane,valid_from:policy.confirmed_at,expires_at:policy.eligible_until,mode};
    // These are narrow local fixture assertions from the operator-owned opt-in.
    // A later release runner must supply independent resource and control evidence.
    let inputs=Inputs{mode,operator_opt_in:true,capacity_ok:true,consecutive_checkins:2,
        control_fresh:true,rootless_delegated:true,expected:lane,qualification:Some(proof),authorization:Some(proof),now:now()?};
    reserve(&root,&claim,inputs).map_err(|problem|match problem {
        Blocked::AlreadyReserved=>io::Error::new(io::ErrorKind::AlreadyExists,"Offline fixture already reserved"),
        Blocked::Admission(_)|Blocked::WrongClaim=>error("Offline fixture no longer admitted"),
        _=>error("Cannot reserve the offline fixture"),
    })?;
    let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).open(root.join(out))?;
    file.write_all(&claim.input)?;
    file.sync_all()?;
    File::open(&root)?.sync_all()?;
    println!("DEBIAN_OFFLINE_FIXTURE_STAGED_ONCE; DISPATCH_OFF");
    if render {
        let (kind,target)=match policy.fixture.as_str() {
            "png"=>(crate::offline_renderer::Kind::Png,"returned-offline-fixture.png"),
            "xlsx"=>(crate::offline_renderer::Kind::Xlsx,"returned-offline-fixture.xlsx"),
            _=>return Err(error("Unsupported render fixture")),
        };
        let deadline=policy.eligible_until.min(claim.lease_until);
        let rendered=crate::offline_renderer::request(kind,&claim.input,deadline)?;
        if now()?>=deadline {return Err(error("Offline fixture expired before publishing"));}
        publish_artifact(&root,target,&rendered,deadline,now)?;
        println!("DEBIAN_OFFLINE_FIXTURE_RENDER_VERIFIED; DISPATCH_OFF");
    }
    Ok(())
}

pub(crate) fn publish_artifact(root:&Path,target:&str,bytes:&[u8],deadline:u64,clock:impl Fn()->io::Result<u64>)->io::Result<()> {
    let limit=match target {
        "returned-offline-fixture.png"|"returned-offline-fixture.xlsx"=>2*1024*1024,
        "returned-offline-word.pdf"=>12*1024*1024,
        _=>return Err(error("Artifact publication refused")),
    };
    if bytes.is_empty() || bytes.len()>limit || clock()?>=deadline {
        return Err(error("Artifact publication refused"));
    }
    let tmp=root.join(".verified-artifact.pending");
    let final_name=root.join(target);
    let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600).open(&tmp)?;
    let result=(|| {
        file.write_all(bytes)?;
        file.sync_all()?;
        if clock()?>=deadline {return Err(error("Artifact expired before publication"));}
        // Link publishes all bytes at once and cannot replace an existing artifact.
        std::fs::hard_link(&tmp,&final_name)?;
        File::open(root)?.sync_all()?;
        Ok(())
    })();
    drop(file);
    let removed=std::fs::remove_file(&tmp);
    result.and(removed)
}
pub(crate) fn parse_key(hex:&str)->io::Result<[u8;32]> {
    if hex.len()!=64 || !hex.bytes().all(|b|b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
        return Err(error("Invalid offline authority pin"));
    }
    let mut out=[0;32];
    for (i,b) in out.iter_mut().enumerate() {
        *b=u8::from_str_radix(&hex[2*i..2*i+2],16).map_err(|_|error("Invalid offline authority pin"))?;
    }
    Ok(out)
}

fn same_digest(data:&[u8],expected:&str)->bool {
    let hash=digest::digest(&digest::SHA256,data);
    let rendered=hash.as_ref().iter().map(|b|format!("{b:02x}")).collect::<String>();
    rendered==expected
}

fn fixture(kind:&str)->Option<(&'static str,&'static str,usize,&'static str,&'static str)> {
    match kind {
        "png" => Some(("image-reducer","still-image-to-png-v1",162,
            "a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254","verified-kamaji-fixture.png")),
        "xlsx" => Some(("data-to-excel","closed-plain-xlsx-v1",340,
            "167805703eaf7e2305afcc2ff5d4249fcf97dfa5fa4a353d9283c5191b177084","verified-kamaji-fixture.json")),
        _=>None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn input_scope_is_exact_and_closed() {
        assert!(fixture("png").is_some());
        assert!(fixture("xlsx").is_some());
        for name in ["live","json","../png","PNG","jpeg"] {assert!(fixture(name).is_none());}
        assert!(parse_key(&"a".repeat(64)).is_ok());
        for invalid in ["", "zz", &"G".repeat(64), &"é".repeat(32)] {assert!(parse_key(invalid).is_err());}
    }
    #[test] fn atomic_no_clobber_and_expiry(){
        use std::{cell::Cell,os::unix::fs::DirBuilderExt};
        let bytes=ring::rand::generate::<[u8;8]>(&ring::rand::SystemRandom::new()).unwrap().expose();
        let dir=std::env::temp_dir().join(format!("mr-atomic-{:016x}",u64::from_ne_bytes(bytes)));
        std::fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let name="returned-offline-fixture.png";
        let t=Cell::new(1);
        let denied=publish_artifact(&dir,name,b"complete",2,||{let n=t.get();t.set(2);Ok(n)});
        assert!(denied.is_err());assert!(std::fs::read_dir(&dir).unwrap().next().is_none());
        publish_artifact(&dir,name,b"complete",2,||Ok(1)).unwrap();
        assert!(publish_artifact(&dir,name,b"changed",2,||Ok(1)).is_err());
        assert_eq!(std::fs::read(dir.join(name)).unwrap(),b"complete");
        assert_eq!(std::fs::read_dir(&dir).unwrap().count(),1);
        std::fs::remove_file(dir.join(name)).unwrap();
        std::fs::remove_dir(dir).unwrap();
    }
    #[test] fn wait_is_bounded_and_does_not_consume_missing_claim_or_accept_symlink() {
        use std::{os::unix::fs::{symlink,DirBuilderExt},time::Duration};
        let bytes=ring::rand::generate::<[u8;8]>(&ring::rand::SystemRandom::new()).unwrap().expose();
        let dir=std::env::temp_dir().join(format!("mr-wait-{:016x}",u64::from_ne_bytes(bytes)));
        std::fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let claim=dir.join("claim");
        assert_eq!(wait_for_claim(&claim,Duration::from_millis(15),||Ok(true)).unwrap_err().kind(),
            io::ErrorKind::TimedOut);
        assert!(!claim.exists());
        symlink(dir.join("absent"),&claim).unwrap();
        assert!(wait_for_claim(&claim,Duration::from_secs(1),||Ok(true)).is_err());
        std::fs::remove_file(&claim).unwrap();
        std::fs::write(&claim,b"fixture").unwrap();
        assert!(wait_for_claim(&claim,Duration::from_secs(1),||Ok(false)).is_err());
        assert!(wait_for_claim(&claim,Duration::from_secs(1),||Ok(true)).is_ok());
        std::fs::remove_file(&claim).unwrap();
        std::fs::remove_dir(&dir).unwrap();
    }
    #[test] fn no_entry_for_noncanonical_path() {
        assert!(stage(Path::new("."),false).is_err());
    }
}