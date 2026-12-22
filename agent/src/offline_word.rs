//! Explicit offline-only Word receipt verification, separate from the small job ledger.
use crate::{error,now,offline_dispatch::publish_artifact,word_artifact::{Expected,verified_pdf}};
use serde::Deserialize;
use std::{fs::{File,OpenOptions},io::{self,Read},os::unix::fs::{MetadataExt,OpenOptionsExt},path::Path};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Policy {
    mode:String, job:String, worker:String, manifest:String, release:String, owner:String, input:String,
    worker_proof:String, qualification:String, issued:u64, deadline:u64, peer_public_hex:String,
}
fn secretless_matrix(dir:&Path,name:&str,max:u64,uid:u32)->io::Result<(File,u64)> {
    let f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC)
        .open(dir.join(name))?;
    let m=f.metadata()?;
    if !m.is_file() || m.nlink()!=1 || m.uid()!=uid || m.mode()&0o777!=0o600 || m.len()==0 || m.len()>max {
        return Err(error("Untrusted Word review input"));
    }
    Ok((f,m.len()))
}
fn bytes(f:File,max:u64)->io::Result<Vec<u8>> {
    let mut v=Vec::new();
    f.take(max+1).read_to_end(&mut v)?;
    if v.len() as u64>max {return Err(error("Word review input grew"));}
    Ok(v)
}
pub(crate) fn verify(dir:&Path)->io::Result<()> {
    let uid=unsafe {libc::geteuid()};
    if uid==0 || dir.canonicalize()?.as_path()!=dir ||
       !dir.file_name().and_then(|n|n.to_str()).is_some_and(|n|n.starts_with("lab-kamaji-debian-word-")) {
        return Err(error("Expected private non-root offline Word review"));
    }
    let m=std::fs::metadata(dir)?;
    if !m.is_dir() || m.uid()!=uid || m.mode()&0o777!=0o700 {
        return Err(error("Untrusted Word review directory"));
    }
    let (policy,_)=secretless_matrix(dir,"offline-word-opt-in.json",4096,uid)?;
    let p:Policy=serde_json::from_slice(&bytes(policy,4096)?).map_err(|_|error("Invalid offline Word opt-in"))?;
    if p.mode!="offline-word-review" || p.issued>now()? || p.deadline<=now()? {
        return Err(error("Offline Word review opt-in is missing or expired"));
    }
    let key=crate::offline_dispatch::parse_key(&p.peer_public_hex)?;
    let e=Expected{job:&p.job,worker:&p.worker,manifest:&p.manifest,release:&p.release,owner:&p.owner,input:&p.input,
        worker_proof:&p.worker_proof,qualification:&p.qualification,issued:p.issued,deadline:p.deadline,pinned_peer:&key};
    let (pdf,len)=secretless_matrix(dir,"review-artifact.pdf",12*1024*1024,uid)?;
    let (receipt,_)=secretless_matrix(dir,"review-receipt.json",4096,uid)?;
    let result=verified_pdf(pdf,len as usize,&bytes(receipt,4096)?,&e,||now().unwrap_or(u64::MAX))?;
    publish_artifact(dir,"returned-offline-word.pdf",&result,p.deadline,now)?;
    println!("DEBIAN_OFFLINE_WORD_SIGNED_RECEIPT_ACCEPTED; DISPATCH_OFF");
    Ok(())
}
#[cfg(test)]
mod tests{
    #[test] fn refuses_noncanonical_word_state(){
        assert!(super::verify(std::path::Path::new(".")).is_err());
    }
}