//! Credential-free, same-account lab status channel. No routing authority.
pub mod projection;
use std::{fs::{self, File, OpenOptions}, io::{self, Read, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt}, path::Path, time::{SystemTime, UNIX_EPOCH}};
const FILE: &str = "control.status";
const NEXT: &str = "control.status.next";
const MAX: usize = 96;
const FRESH_SECS: u64 = 45;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Status { Unavailable, Pending, Checking, Degraded, Stale }
impl Status {
    pub fn key(self) -> &'static str {
        match self { Self::Unavailable=>"unavailable", Self::Pending=>"pending", Self::Checking=>"checking",
            Self::Degraded=>"degraded", Self::Stale=>"stale" }
    }
    pub fn label(self) -> &'static str {
        match self {
            Self::Unavailable=>"Worker control status unavailable",
            Self::Pending=>"Offline Kamaji: waiting for approval",
            Self::Checking=>"Offline Kamaji: authenticated check-in",
            Self::Degraded=>"Offline Kamaji: check-in degraded",
            Self::Stale=>"Offline Kamaji: last check-in stale",
        }
    }
}
fn uid() -> u32 { unsafe { libc::geteuid() } }
fn time() -> io::Result<u64> {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|x|x.as_secs()).map_err(io::Error::other)
}
pub fn check_directory(dir: &Path) -> io::Result<()> {
    let meta=fs::symlink_metadata(dir)?;
    if !dir.is_absolute() || !meta.is_dir() || meta.uid()!=uid() || meta.mode()&0o777!=0o700
        || dir.canonicalize()?.as_path()!=dir {
        return Err(io::Error::other("Status requires the exact private lab directory"));
    }
    Ok(())
}
pub fn publish(dir:&Path, status:Status) -> io::Result<()> {
    check_directory(dir)?;
    if !matches!(status,Status::Pending|Status::Checking|Status::Degraded){
        return Err(io::Error::other("Status is a reader-only interpretation"));
    }
    let now=time()?;
    let next=dir.join(NEXT);
    let mut file=OpenOptions::new().write(true).create_new(true).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW|libc::O_CLOEXEC).open(&next)?;
    let result=(|| {
        writeln!(file,"mr-control-v1 offline-lab {} {now}",status.key())?;
        file.sync_all()?;
        drop(file);
        fs::rename(&next,dir.join(FILE))?;
        File::open(dir)?.sync_all()
    })();
    if result.is_err() { let _=fs::remove_file(next); }
    result
}
fn parse(raw:&str, now:u64) -> Option<Status> {
    let (phase,stamp)=raw.strip_prefix("mr-control-v1 offline-lab ")?.strip_suffix('\n')?.split_once(' ')?;
    let stamp_num=stamp.parse::<u64>().ok()?;
    if stamp_num.to_string()!=stamp || stamp_num>now { return None; }
    let status=match phase { "pending"=>Status::Pending, "checking"=>Status::Checking,
        "degraded"=>Status::Degraded, _=>return None };
    Some(if now-stamp_num>=FRESH_SECS { Status::Stale } else { status })
}
fn read_inner(dir:&Path)->io::Result<Option<Status>> {
    check_directory(dir)?;
    let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC)
        .open(dir.join(FILE))?;
    let meta=file.metadata()?;
    if !meta.is_file() || meta.nlink()!=1 || meta.uid()!=uid() || meta.mode()&0o777!=0o600
        || meta.len()==0 || meta.len()>MAX as u64 { return Ok(None); }
    let mut raw=String::new();
    file.take((MAX+1) as u64).read_to_string(&mut raw)?;
    Ok(if raw.len()>MAX { None } else { parse(&raw,time()?) })
}
pub fn read(dir:&Path)->Status { read_inner(dir).ok().flatten().unwrap_or(Status::Unavailable) }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn strict_wire_freshness_and_scope() {
        assert_eq!(parse("mr-control-v1 offline-lab checking 100\n",144),Some(Status::Checking));
        assert_eq!(parse("mr-control-v1 offline-lab checking 100\n",145),Some(Status::Stale));
        assert_eq!(parse("mr-control-v1 offline-lab checking 100\n",99),None);
        assert_eq!(parse("mr-control-v1 offline-lab pending 100\n",100),Some(Status::Pending));
        assert_eq!(parse("mr-control-v1 offline-lab degraded 100\n",100),Some(Status::Degraded));
        assert_eq!(parse("mr-control-v1 production checking 100\n",100),None);
        assert_eq!(parse("mr-control-v1 offline-lab checking 100 extra\n",100),None);
        assert_eq!(parse("mr-control-v1 offline-lab ready 100\n",100),None);
    }
}
