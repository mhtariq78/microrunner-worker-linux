//! Concrete OCI batch renderer. Never takes commands, images, or arguments
//! from the network. Long-lived session services require a separate adapter.
use crate::artifact_podman::{self,ArtifactRequest,QualifiedOci};
use std::{fs,io::{Read,Write,ErrorKind},os::{fd::{AsRawFd,RawFd},unix::fs::MetadataExt},
    path::{Path,PathBuf},process::{Child,Command,Stdio},time::{Duration,Instant}};

#[derive(Debug,PartialEq,Eq)]
pub(crate) struct EngineError;

const MAX_OUTPUT:usize=4_000_000;
const PODMAN:&str="/usr/bin/podman";

struct ChildGuard(Child);
impl Drop for ChildGuard {
    fn drop(&mut self) {
        if self.0.try_wait().ok().flatten().is_none() {
            let _=self.0.kill();
            let _=self.0.wait();
        }
    }
}

fn nonblocking(fd:RawFd)->Result<(), EngineError> {
    let flags=unsafe{libc::fcntl(fd,libc::F_GETFL)};
    if flags<0 || unsafe{libc::fcntl(fd,libc::F_SETFL,flags|libc::O_NONBLOCK)}!=0 {
        return Err(EngineError);
    }
    Ok(())
}

fn execute(command:&mut Command, input:&[u8], output_limit:usize, timeout:Duration)->Result<Vec<u8>, EngineError> {
    let end=Instant::now()+timeout;
    let child=command.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_|EngineError)?;
    let mut child=ChildGuard(child);
    let mut tx=child.0.stdin.take();
    let mut rx=child.0.stdout.take().ok_or(EngineError)?;
    nonblocking(tx.as_ref().ok_or(EngineError)?.as_raw_fd())?;
    nonblocking(rx.as_raw_fd())?;
    let (mut sent,mut received,mut eof)=(0,Vec::new(),false);
    let mut part=[0u8;16*1024];
    loop {
        if Instant::now()>=end {return Err(EngineError)}
        let mut progress=false;
        if sent==input.len(){ drop(tx.take()); }
        if let Some(pipe)=tx.as_mut(){
            match pipe.write(&input[sent..]) {
                Ok(n) if n>0=>{sent+=n;progress=true;},
                Err(e) if matches!(e.kind(),ErrorKind::Interrupted|ErrorKind::WouldBlock)=>{},
                _=>return Err(EngineError),
            }
        }
        if !eof {
            match rx.read(&mut part) {
                Ok(0)=>{eof=true;progress=true;},
                Ok(n)=>{if received.len()+n>output_limit{return Err(EngineError)}
                    received.extend_from_slice(&part[..n]);progress=true;},
                Err(e) if matches!(e.kind(),ErrorKind::Interrupted|ErrorKind::WouldBlock)=>{},
                _=>return Err(EngineError),
            }
        }
        if let Some(status)=child.0.try_wait().map_err(|_|EngineError)?{
            if !status.success() || sent!=input.len(){return Err(EngineError)}
            if eof {return Ok(received)}
        }
        if !progress {std::thread::sleep(Duration::from_millis(5))}
    }
}

pub(crate) struct RootlessArtifactEngine<'a> {
    pub recipes:&'a [QualifiedOci<'a>],
    pub home:PathBuf,
    pub permit_current:&'a dyn Fn()->bool,
}

fn private_runtime(dir:&Path, uid:u32)->bool {
    dir.canonicalize().is_ok_and(|p|p==dir)
        && fs::symlink_metadata(dir).is_ok_and(|m|m.is_dir()&&m.uid()==uid&&m.mode()&0o777==0o700)
}

pub(crate) fn live_recipe_available(home:&Path,image:&str)->bool {
    let uid=unsafe{libc::geteuid()};
    let dir=PathBuf::from(format!("/run/user/{uid}"));
    if uid==0 || !private_runtime(&dir,uid) || !home.is_absolute() ||
        !home.canonicalize().is_ok_and(|p|p==home) ||
        !fs::symlink_metadata(home).is_ok_and(|m|m.is_dir()&&m.uid()==uid&&m.mode()&0o022==0) ||
        !fs::metadata(PODMAN).is_ok_and(|m|m.is_file()&&m.uid()==0&&m.mode()&0o022==0) {
        return false;
    }
    let command=|| {
        let mut c=Command::new(PODMAN);
        c.env_clear().env("HOME",home).env("XDG_RUNTIME_DIR",&dir).env("PATH","/usr/bin:/bin")
            .current_dir(home).arg("--remote=false");
        c
    };
    let state=execute(command().args(["info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}"]),
        b"",256,Duration::from_secs(3));
    if !state.is_ok_and(|s|std::str::from_utf8(&s).is_ok_and(|v|v.trim()=="true|v2")) {
        return false;
    }
    let expected=image.strip_prefix("sha256:").unwrap_or(image);
    execute(command().args(["image","inspect","--format","{{.Id}}",image]),b"",256,Duration::from_secs(3))
        .is_ok_and(|s|std::str::from_utf8(&s).is_ok_and(|v|{
            let v=v.trim(); v.strip_prefix("sha256:").unwrap_or(v)==expected
        }))
}

impl RootlessArtifactEngine<'_> {
    pub(crate) fn execute_job(&self, claim:&ArtifactRequest<'_>)->Result<Vec<u8>, EngineError> {
        let uid=unsafe{libc::geteuid()};
        let dir=PathBuf::from(format!("/run/user/{uid}"));
        if uid==0 || !private_runtime(&dir,uid) || !self.home.is_absolute()
            || self.home.canonicalize().ok().as_ref()!=Some(&self.home)
            || !fs::symlink_metadata(&self.home).is_ok_and(|m|m.is_dir()&&m.uid()==uid&&m.mode()&0o022==0)
            || !fs::metadata(PODMAN).is_ok_and(|m|m.is_file()&&m.uid()==0&&m.mode()&0o022==0)
            || !(self.permit_current)() || claim.service=="data-to-excel" {
            return Err(EngineError)
        }
        let mut recipes=self.recipes.iter().filter(|r|
            (r.service,r.variant,r.manifest,r.release)==(claim.service,claim.variant,
                claim.manifest_sha256,claim.release_sha256));
        let recipe=recipes.next().ok_or(EngineError)?;
        if recipes.next().is_some(){return Err(EngineError)}
        let base=||{
            let mut cmd=Command::new(PODMAN);
            cmd.env_clear().env("HOME",&self.home).env("XDG_RUNTIME_DIR",&dir).env("PATH","/usr/bin:/bin")
                .current_dir(&self.home);
            cmd
        };
        let mut probe=base();
        probe.args(["--remote=false","info","--format","{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}"]);
        let state=execute(&mut probe,b"",256,Duration::from_secs(3))?;
        let rootless=std::str::from_utf8(&state).is_ok_and(|s|s.trim()=="true|v2");
        let now=crate::now().map_err(|_|EngineError)?;
        let plan=artifact_podman::plan(claim,recipe,now,(self.permit_current)(),rootless)
            .map_err(|_|EngineError)?;
        let mut cmd=base();
        cmd.args(plan.argv);
        // Podman also enforces the same timeout inside the runtime. Its
        // own --rm handles normal container cleanup.
        execute(&mut cmd,claim.input,MAX_OUTPUT,Duration::from_secs(plan.deadline_seconds.into()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bounds_local_renderer_io_and_time() {
        let big=vec![b'i';100_000];
        let mut cat=Command::new("/usr/bin/cat");
        assert_eq!(execute(&mut cat,&big,big.len(),Duration::from_secs(2)).unwrap(),big);
        assert_eq!(execute(&mut Command::new("/usr/bin/cat"),&big,1024,Duration::from_secs(2)),Err(EngineError));
        let mut wait=Command::new("/usr/bin/sleep");
        wait.arg("2");
        assert_eq!(execute(&mut wait,b"",1024,Duration::from_millis(30)),Err(EngineError));
    }
}
