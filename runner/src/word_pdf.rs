//! Offline Word-to-PDF service qualification. Not a customer dispatcher.
use super::{effective_uid, podman, probe, Probe};
use std::{fs, io::{self,Read,Seek,SeekFrom,Write}, os::unix::fs::{DirBuilderExt,MetadataExt,OpenOptionsExt,PermissionsExt}, path::{Path,PathBuf}, process::{Command,Stdio}, sync::mpsc, thread, time::{Duration,Instant}};
const IMAGE: &str = "sha256:b7228c8573814f86d94e2e3f51553735021295d95d840157246c1891490f4028";
const DOC: &[u8] = include_bytes!("../fixtures/word-pdf-v1/input.docx");
const GOLD: &[u8] = include_bytes!("../fixtures/word-pdf-v1/reference.pdf");
const FIXTURE: &str = "word-pdf-pinned-v1";
const LIMIT: usize = 12*1024*1024;
const MARKER: &[u8] = b"MR_PDF_SANDBOX_OK\n";
const VERIFY: &[u8] = br#"set -eu
test "$(id -u):$(id -g)" = 65534:65534
test "$(ls -1 /sys/class/net)" = lo
grep -Eq '^CapEff:[[:space:]]+0+$' /proc/self/status
grep -Eq '^NoNewPrivs:[[:space:]]+1$' /proc/self/status
for target in / /input.docx; do
    awk -v target="$target" '$2==target && $4 ~ /(^|,)ro(,|$)/ {ok=1} END{exit !ok}' /proc/mounts
done
test "$(cat /sys/fs/cgroup/cpu.max)" = '80000 100000'
test "$(cat /sys/fs/cgroup/memory.max)" = 536870912
test "$(cat /sys/fs/cgroup/memory.swap.max)" = 0
test "$(cat /sys/fs/cgroup/pids.max)" = 96
printf '%s\n' MR_PDF_SANDBOX_OK
exec /usr/local/bin/convert-docx
"#;

fn limits_at(p:&Path)->bool {
    [("cpu.max","80000 100000"),("memory.max","536870912"),("memory.swap.max","0"),("pids.max","96")].into_iter().all(|(file,value)|fs::read_to_string(p.join(file)).is_ok_and(|s|s.trim()==value))
}
fn scope_path(s:&str)->Option<PathBuf>{
    let raw=s.trim_end_matches('\n').strip_prefix("0::/")?;
    let tail=raw.rsplit('/').next()?.strip_prefix("mr-word-pdf-check-")?;
    if tail.is_empty() || !raw.split('/').all(|c| !c.is_empty() && c!="." && c!=".." && c.bytes().all(|b|b.is_ascii_alphanumeric()|| b"_.-".contains(&b))){return None}
    Some(Path::new("/sys/fs/cgroup").join(raw))
}
pub(super) fn bounded(exe:&Path,global:&[&str],args:&[&str],limit:usize,timeout:u64)->Result<(Option<i32>,Vec<u8>),&'static str>{
    let mut c=Command::new(exe);
    c.current_dir("/").args(global).args(args);
    for k in ["CONTAINER_HOST","CONTAINER_CONNECTION","DOCKER_HOST","CONTAINERS_CONF","CONTAINERS_CONF_OVERRIDE","CONTAINERS_STORAGE_CONF","LD_PRELOAD","LD_LIBRARY_PATH","LD_AUDIT"]{c.env_remove(k);}
    c.env("PATH","/usr/bin:/usr/sbin:/bin:/sbin").env("LC_ALL","C");
    let mut child=c.stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().map_err(|_|"podman_command_failed")?;
    let stdout=child.stdout.take().expect("piped stdout");
    let (tx,rx)=mpsc::sync_channel(1);
    thread::spawn(move ||{let mut out=Vec::new();let result=stdout.take(limit as u64+1).read_to_end(&mut out).map(|_|out);let _=tx.send(result);});
    let deadline=Instant::now()+Duration::from_secs(timeout);
    let status=loop {
        match child.try_wait() {
            Ok(Some(status))=>break status.code(),
            Ok(None) if Instant::now()<deadline=>thread::sleep(Duration::from_millis(20)),
            _=>{let _=child.kill();let _=child.wait();return Err("podman_command_unfinished")}
        }
    };
    let bytes=rx.recv_timeout(deadline.saturating_duration_since(Instant::now())).map_err(|_|"podman_output_unfinished")?.map_err(|_|"podman_output_unreadable")?;
    if bytes.len()>limit{return Err("podman_output_too_large")}
    Ok((status,bytes))
}

// Podman's foreground attach can stall on a pipe after a converter exits.
// Use ordinary file descriptors within the private runtime tmpfs and enforce the
// maximum file size in the child. The only shell source here is this literal.
pub(super) fn render(exe:&Path,global:&[&str],args:&[&str],input:&Path,output:&Path)->Result<(Option<i32>,Vec<u8>),&'static str>{
    let stdin=fs::File::open(input).map_err(|_|"fixture_input_unavailable")?;
    let mut stdout=fs::OpenOptions::new().read(true).write(true).create_new(true).mode(0o600).open(output).map_err(|_|"fixture_output_unavailable")?;
    let mut c=Command::new("/bin/sh");
    c.current_dir("/").args(["-c","ulimit -f 12288 || exit 70; exec \"$@\"","mr-podman-capped"]).arg(exe).args(global).args(args);
    for k in ["CONTAINER_HOST","CONTAINER_CONNECTION","DOCKER_HOST","CONTAINERS_CONF","CONTAINERS_CONF_OVERRIDE","CONTAINERS_STORAGE_CONF","LD_PRELOAD","LD_LIBRARY_PATH","LD_AUDIT"]{c.env_remove(k);}
    c.env("PATH","/usr/bin:/usr/sbin:/bin:/sbin").env("LC_ALL","C");
    let mut child=c.stdin(stdin).stdout(stdout.try_clone().map_err(|_|"fixture_output_unavailable")?).stderr(Stdio::null()).spawn().map_err(|_|"fixture_execution_unavailable")?;
    let deadline=Instant::now()+Duration::from_secs(28);
    let status=loop {
        match child.try_wait(){
            Ok(Some(status))=>break status.code(),
            Ok(None) if Instant::now()<deadline=>thread::sleep(Duration::from_millis(20)),
            _=>{let _=child.kill();let _=child.wait();return Err("fixture_execution_unfinished");}
        }
    };
    let mut bytes=Vec::new();
    stdout.seek(SeekFrom::Start(0)).and_then(|_|stdout.take(LIMIT as u64+1).read_to_end(&mut bytes)).map_err(|_|"fixture_output_unreadable")?;
    if bytes.len()>LIMIT{return Err("fixture_output_too_large")}
    Ok((status,bytes))
}

fn pdf_eq(bytes:&[u8],expected:&[u8])->bool {
    if bytes.len()!=expected.len()|| !bytes.starts_with(b"%PDF-") || !bytes.ends_with(b"%%EOF\n"){return false;}
    fn replace(data:&mut [u8],prefix:&[u8],n:usize,class:fn(u8)->bool){
        let mut i=0;
        while i+prefix.len()+n<=data.len(){
            if data[i..].starts_with(prefix) {
                let x=i+prefix.len();let v=&mut data[x..x+n];
                if v.iter().all(|&b|class(b)){v.fill(b'0');}
                i=x+n;
            }else{i+=1;}
        }
    }
    fn normalize(p:&[u8])->Vec<u8>{
        let mut p=p.to_vec();
        let digit=|b:u8|b.is_ascii_digit();
        let hex=|b:u8|b.is_ascii_hexdigit();
        for prefix in [b"/CreationDate(D:".as_slice(),b"/ModDate(D:"]{replace(&mut p,prefix,14,digit);}
        for prefix in [b"<xmp:CreateDate>".as_slice(),b"<xmp:ModifyDate>",b"<xmp:MetadataDate>"]{replace(&mut p,prefix,20,|b|b.is_ascii_digit()||b"-:TZ".contains(&b));}
        replace(&mut p,b"/DocChecksum /",32,hex);
        if let Some(i)=p.windows(5).rposition(|w|w==b"/ID ["){
            let end=p[i..].iter().position(|&b|b==b']').unwrap_or(0);
            if end < 100 {replace(&mut p[i..i+end],b"<",32,hex);}
        }
        p
    }
    normalize(bytes)==normalize(expected)
}
struct Fixture(PathBuf);
impl Drop for Fixture {
    fn drop(&mut self){let _=fs::remove_file(self.0.join("input.docx"));let _=fs::remove_file(self.0.join("proof.sh"));let _=fs::remove_file(self.0.join("out.pdf"));let _=fs::remove_dir(&self.0);}
}
fn run()->Result<(),&'static str>{
    if std::env::consts::ARCH!="x86_64"{return Err("pinned_image_architecture_unsupported")}
    let uid=fs::read_to_string("/proc/self/status").ok().and_then(|s|effective_uid(&s)).filter(|&u|u>0).ok_or("rootless_worker_required")?;
    let scope=fs::read_to_string("/proc/self/cgroup").ok().and_then(|s|scope_path(&s)).filter(|p|limits_at(p)).ok_or("verified_cpu_memory_swap_pids_scope_required")?;
    if probe()!=Probe::AwaitingFixture{return Err("rootless_podman_probe_failed")}
    let podman=podman().ok_or("podman_binary_not_found")?;
    let (code,out)=bounded(&podman,&["--remote=false","--cgroup-manager=cgroupfs"],&["image","inspect","--format","{{.Id}}|{{.Architecture}}",IMAGE],128,8).map_err(|_|"pinned_image_inspection_unfinished")?;
    let manifest=String::from_utf8(out).map_err(|_|"pinned_image_identity_mismatch")?;
    let manifest=manifest.trim().strip_prefix("sha256:").unwrap_or(manifest.trim());
    if code!=Some(0)|| manifest != format!("{}|amd64",&IMAGE[7..]){return Err("pinned_image_identity_mismatch")}
    let runtime=PathBuf::from(format!("/run/user/{uid}"));
    let meta=fs::symlink_metadata(&runtime).map_err(|_|"private_runtime_directory_required")?;
    if !meta.is_dir()||meta.uid()!=uid||meta.mode()&0o777!=0o700{return Err("private_runtime_directory_required")}
    let mut entropy=[0u8;16];fs::File::open("/dev/urandom").and_then(|mut f|f.read_exact(&mut entropy)).map_err(|_|"fixture_entropy_unavailable")?;
    let name=format!("mr-pdf-review-{}",entropy.iter().map(|b|format!("{b:02x}")).collect::<String>());
    let dir=runtime.join(&name);
    fs::DirBuilder::new().mode(0o700).create(&dir).map_err(|_|"fixture_directory_unavailable")?;
    let fixture=Fixture(dir);
    let file=fixture.0.join("input.docx");
    let mut f=fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&file).map_err(|_|"fixture_input_unavailable")?;
    f.write_all(DOC).and_then(|_|f.set_permissions(fs::Permissions::from_mode(0o444))).map_err(|_|"fixture_input_unavailable")?;
    drop(f);
    let proof=fixture.0.join("proof.sh");
    let mut f=fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&proof).map_err(|_|"fixture_proof_unavailable")?;
    f.write_all(VERIFY).and_then(|_|f.set_permissions(fs::Permissions::from_mode(0o444))).map_err(|_|"fixture_proof_unavailable")?;
    drop(f);
    let mount=format!("type=bind,src={},target=/input.docx,ro",file.display());
    if bounded(&podman,&["--remote=false","--cgroup-manager=cgroupfs"],&["container","exists",&name],128,8).map_err(|_|"fixture_container_name_check_unfinished")?.0!=Some(1){return Err("fixture_container_name_unavailable")}
    if !limits_at(&scope){return Err("verified_cpu_memory_swap_pids_scope_required")}
    // The enclosing cgroup supplies the enforced limits. The in-container guard independently verifies all four.
    let result=render(&podman,&["--remote=false","--cgroup-manager=cgroupfs"],&["run","-i","--name",&name,"--pull=never","--cgroups=disabled","--cgroupns=private","--network=none","--read-only","--user=65534:65534","--cap-drop=all","--security-opt=no-new-privileges","--log-driver=none","--tmpfs","/tmp:rw,nodev,nosuid,noexec,size=128m,mode=1777","--mount",&mount,"--entrypoint","/bin/sh",IMAGE,"-s"],&proof,&fixture.0.join("out.pdf"));
    let (cleanup,_) = bounded(&podman,&["--remote=false","--cgroup-manager=cgroupfs"],&["rm","--force","--time=0","--ignore",&name],128,15).map_err(|_|"fixture_removal_unfinished")?;
    if cleanup!=Some(0)||bounded(&podman,&["--remote=false","--cgroup-manager=cgroupfs"],&["container","exists",&name],128,8).map_err(|_|"fixture_post_cleanup_check_unfinished")?.0!=Some(1){return Err("fixture_cleanup_unverified")}
    let (code,output)=result.map_err(|_|"fixture_execution_unfinished")?;
    if code!=Some(0){return Err("fixture_or_sandbox_rejected")}
    let pdf=output.strip_prefix(MARKER).ok_or("fixture_sandbox_evidence_missing")?;
    if !pdf_eq(pdf,GOLD){return Err("fixture_pdf_mismatch")}
    Ok(())
}
pub(super) fn qualify() -> io::Result<()> {
    let (state,pass,reason)=match run(){Ok(())=>("fixture_passed",true,"review_only"),Err(e)=>("blocked",false,e)};
    println!(r#"{{"schema":1,"runtime":"linux-podman","service":"word-to-pdf","fixture":"{FIXTURE}","image":"{IMAGE}","state":"{state}","fixture_passed":{pass},"qualified":false,"reason":"{reason}"}}"#);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn rejects_global_or_malformed_cgroup() {
        for v in ["0::/\n","0::/xx/../mr-word-pdf-check-a","0::/mr-word-pdf-check-","0:://mr-word-pdf-check-a","0::/not-our-scope"]{assert!(scope_path(v).is_none());}
        assert!(scope_path("0::/user.slice/mr-word-pdf-check-test\n").is_some());
    }
    #[test] fn compares_gold_without_accepting_changed_render() {
        assert!(pdf_eq(GOLD,GOLD));
        let mut corrupt=GOLD.to_vec();corrupt[8]^=1;
        assert!(!pdf_eq(&corrupt,GOLD));
        assert!(!pdf_eq(&GOLD[..GOLD.len()-1],GOLD));
    }
}
