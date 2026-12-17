//! Local exact-output fixture; not an enrollment or dispatch API.
use super::{effective_uid,podman,probe,Probe};
use crate::word_pdf::{bounded,render};
use std::{fs,io::{self,Write},os::unix::fs::{DirBuilderExt,MetadataExt,OpenOptionsExt},path::{Path,PathBuf}};
const IMAGE:&str="sha256:ff40d86b2f3acb1563119ed379ffbeefcf0edc682525495a04524ddca9eea015";
const MANIFEST:&str="sha256:e66eb50a7153b1c5f63610d2898bb9f88f24205f1d997149c912e908c03da2a3";
const FIXTURE:&str="data-excel-pinned-v1";
const INPUT:&[u8]=include_bytes!("../fixtures/data-excel-v1/input.json");
const GOLD:&[u8]=include_bytes!("../fixtures/data-excel-v1/reference.xlsx");
fn scope(s:&str)->Option<(PathBuf,String)>{
    let raw=s.trim_end_matches('\n').strip_prefix("0::/")?.strip_suffix("/manager")?;
    if !raw.split('/').all(|c|!c.is_empty()&& c!="."&&c!=".."&& c.bytes().all(|b|b.is_ascii_alphanumeric()||b"_.-".contains(&b))){return None;}
    let token=raw.rsplit('/').next()?.strip_prefix("mr-data-excel-check-")?;
    if token.len()!=16||!token.bytes().all(|b|b.is_ascii_digit()||b"abcdef".contains(&b)){return None;}
    Some((Path::new("/sys/fs/cgroup").join(raw),token.to_string()))
}
fn limits(p:&Path)->bool{
    [("cpu.max","100000 100000"),("memory.max","268435456"),("memory.swap.max","0"),("pids.max","96")].into_iter().all(|(f,v)|fs::read_to_string(p.join(f)).is_ok_and(|s|s.trim()==v))
}
fn owned(p:&Path,uid:u32)->bool{
    fs::symlink_metadata(p).is_ok_and(|m|m.is_dir()&&m.uid()==uid&&m.mode()&0o777==0o700)
}
struct IoDir { path:PathBuf, cleaned:bool }
impl IoDir {
    fn finish(&mut self)->io::Result<()> {
        fs::remove_file(self.path.join("input.json"))?;
        fs::remove_file(self.path.join("result.xlsx"))?;
        fs::remove_dir(&self.path)?;
        self.cleaned=true;
        match fs::symlink_metadata(&self.path){
            Err(e) if e.kind()==io::ErrorKind::NotFound=>Ok(()),
            Err(e)=>Err(e),
            Ok(_)=>Err(io::Error::other("fixture I/O still present")),
        }
    }
}
impl Drop for IoDir {
    fn drop(&mut self){
        if self.cleaned{return;}
        let _=fs::remove_file(self.path.join("input.json"));
        let _=fs::remove_file(self.path.join("result.xlsx"));
        let _=fs::remove_dir(&self.path);
    }
}
fn run()->Result<Vec<u8>,&'static str>{
    if std::env::consts::ARCH!="x86_64"{return Err("pinned_image_architecture_unsupported")}
    let uid=fs::read_to_string("/proc/self/status").ok().and_then(|s|effective_uid(&s)).filter(|&u|u>0).ok_or("rootless_worker_required")?;
    let (scope,token)=fs::read_to_string("/proc/self/cgroup").ok().and_then(|s|scope(&s)).filter(|(p,_)|limits(p)).ok_or("verified_cpu_memory_swap_pids_scope_required")?;
    if probe()!=Probe::AwaitingFixture{return Err("rootless_podman_probe_failed")}
    let exe=podman().ok_or("podman_binary_not_found")?;
    let base=PathBuf::from(format!("/run/user/{uid}"));
    if !fs::symlink_metadata("/tmp").is_ok_and(|m|m.is_dir()&&m.uid()==0&&m.mode()&0o1777==0o1777){return Err("private_fixture_store_unavailable")}
    let root=Path::new("/tmp").join(format!("mr-data-excel-store-{token}"));
    let store=root.join("store");let run=root.join("run");let tmp=root.join("tmp");
    if [&base,&root,&store,&run,&tmp].into_iter().any(|p|!owned(p,uid)){return Err("private_fixture_store_unavailable")}
    let [Some(store),Some(run),Some(tmp)]=[store.to_str(),run.to_str(),tmp.to_str()] else{return Err("private_fixture_store_unavailable")};
    let pod=["--remote=false","--cgroup-manager=cgroupfs","--root",store,"--runroot",run,"--tmpdir",tmp,"--storage-driver","vfs"];
    let (code,out)=bounded(&exe,&pod,&["image","inspect","--format","{{.Id}}|{{.Architecture}}",IMAGE],128,8).map_err(|_|"pinned_image_inspection_unfinished")?;
    let found=String::from_utf8(out).map_err(|_|"pinned_image_identity_mismatch")?;
    let found=found.trim().strip_prefix("sha256:").unwrap_or(found.trim());
    if code!=Some(0)||found!=format!("{}|amd64",&IMAGE[7..]){return Err("pinned_image_identity_mismatch")}
    let io=base.join(format!("mr-data-excel-io-{token}"));
    fs::DirBuilder::new().mode(0o700).create(&io).map_err(|_|"fixture_directory_unavailable")?;
    let mut files=IoDir{path:io,cleaned:false};
    let input=files.path.join("input.json");
    let mut f=fs::OpenOptions::new().write(true).create_new(true).mode(0o600).open(&input).map_err(|_|"fixture_input_unavailable")?;
    f.write_all(INPUT).map_err(|_|"fixture_input_unavailable")?;drop(f);
    let name=format!("mr-data-excel-review-{token}");
    if bounded(&exe,&pod,&["container","exists",&name],128,8).map_err(|_|"fixture_container_name_check_unfinished")?.0!=Some(1){return Err("fixture_container_name_unavailable")}
    if !limits(&scope){return Err("verified_cpu_memory_swap_pids_scope_required")}
    let group=format!("/{}/containers",scope.strip_prefix("/sys/fs/cgroup").map_err(|_|"container_delegation_unavailable")?.display());
    let ret=render(&exe,&pod,&["run","--interactive","--name",&name,"--pull=never","--cgroup-parent",&group,"--cgroupns=private","--memory=128m","--memory-swap=128m","--pids-limit=32","--cpus=1","--read-only","--network=none","--user=65532:65532","--cap-drop=all","--security-opt=no-new-privileges","--log-driver=none",IMAGE],&input,&files.path.join("result.xlsx"));
    let (removed,_)=bounded(&exe,&pod,&["rm","--force","--time=0","--ignore",&name],128,15).map_err(|_|"fixture_removal_unfinished")?;
    if removed!=Some(0)||bounded(&exe,&pod,&["container","exists",&name],128,8).map_err(|_|"fixture_post_cleanup_check_unfinished")?.0!=Some(1){return Err("fixture_cleanup_unverified")}
    let (code,data)=ret?;
    if code!=Some(0){return Err("fixture_container_rejected")}
    if data!=GOLD{return Err("fixture_workbook_mismatch")}
    files.finish().map_err(|_|"fixture_io_cleanup_unverified")?;
    Ok(data)
}
pub(super) fn qualify()->io::Result<()> {
    let (state,pass,reason)=match run(){Ok(_)=>("fixture_passed",true,"review_only"),Err(e)=>("blocked",false,e)};
    println!(r#"{{"schema":1,"runtime":"linux-podman","service":"data-to-excel","fixture":"{FIXTURE}","image":"{IMAGE}","manifest":"{MANIFEST}","state":"{state}","fixture_passed":{pass},"qualified":false,"reason":"{reason}"}}"#);
    Ok(())
}
#[cfg(test)] mod tests{
    use super::*;
    #[test] fn only_excel_scope_with_hex_token(){
        assert!(scope("0::/user.slice/mr-data-excel-check-0123456789abcdef/manager\n").is_some());
        for s in ["0::/","0::/mr-word-pdf-check-0123456789abcdef","0::/../mr-data-excel-check-0123456789abcdef","0::/mr-data-excel-check-0123456789abcdeg/manager"]{assert!(scope(s).is_none());}
    }
}

#[cfg(feature="fixed-review-bridge")]
fn read_review_fixture<R:io::Read>(r:R)->io::Result<()> {
    use io::Read;
    let mut provided=Vec::with_capacity(INPUT.len()+1);
    r.take((INPUT.len()+1) as u64).read_to_end(&mut provided)?;
    if provided.as_slice()!=INPUT{
        return Err(io::Error::new(io::ErrorKind::InvalidInput,"fixed review fixture mismatch"));
    }
    Ok(())
}

#[cfg(feature="fixed-review-bridge")]
pub(super) fn review_render_fixed()->io::Result<()> {
    use std::{sync::mpsc,thread,time::Duration};
    let (tx,rx)=mpsc::sync_channel(1);
    thread::spawn(move||{let _=tx.send(read_review_fixture(io::stdin().lock()));});
    rx.recv_timeout(Duration::from_secs(5)).map_err(|_|io::Error::new(io::ErrorKind::TimedOut,"fixed review fixture not completed"))??;
    let actual=run().map_err(io::Error::other)?;
    io::stdout().lock().write_all(&actual)
}

#[cfg(all(test,feature="fixed-review-bridge"))]
mod fixed_review_tests{
    use super::*;
    #[test] fn accepts_only_complete_fixture_with_no_trailing_data(){
        assert!(read_review_fixture(INPUT).is_ok());
        assert!(read_review_fixture(&INPUT[..INPUT.len()-1]).is_err());
        let mut changed=INPUT.to_vec();
        changed[INPUT.len()/2]^=1;
        assert!(read_review_fixture(changed.as_slice()).is_err());
        let mut longer=INPUT.to_vec();
        longer.extend_from_slice(b"extra");
        let mut source=longer.as_slice();
        assert!(read_review_fixture(&mut source).is_err());
        assert_eq!(source,b"xtra");
    }
}
