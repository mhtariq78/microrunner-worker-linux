//! One-way, credential-free status projection for a separate console identity.
use super::{parse, time, uid, Status, MAX};
use std::{ffi::CString, fs::{File, OpenOptions}, io::{self, Read, Write},
    os::{fd::{AsRawFd, FromRawFd}, unix::fs::{MetadataExt, OpenOptionsExt}},
    path::PathBuf};

#[derive(Clone)]
pub struct Projection {
    dir: PathBuf,
    writer: u32,
    group: u32,
}

fn invalid() -> io::Error { io::Error::other("Invalid isolated control status projection") }

impl Projection {
    pub fn new(dir: PathBuf, writer: u32, group: u32) -> io::Result<Self> {
        if !dir.is_absolute() || !dir.file_name().and_then(|s|s.to_str()).is_some_and(|s|s.starts_with("lab-mr-status-"))
            || writer == 0 || group == 0 {
            return Err(invalid());
        }
        Ok(Self { dir, writer, group })
    }

    fn directory(&self) -> io::Result<File> {
        if self.dir.canonicalize()? != self.dir { return Err(invalid()); }
        let d = OpenOptions::new().read(true)
            .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC)
            .open(&self.dir)?;
        let m = d.metadata()?;
        if m.uid()!=self.writer || m.gid()!=self.group || m.mode() & 0o7777 != 0o2750 {
            return Err(invalid());
        }
        Ok(d)
    }

    fn open(d: &File, name: &CString, flags: i32, mode: u32) -> io::Result<File> {
        let fd = unsafe { libc::openat(d.as_raw_fd(),name.as_ptr(),flags | libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC,mode) };
        if fd < 0 { return Err(io::Error::last_os_error()); }
        Ok(unsafe { File::from_raw_fd(fd) })
    }

    fn read_inner(&self) -> io::Result<Option<Status>> {
        let d = self.directory()?;
        let f = Self::open(&d,&CString::new("control.status").unwrap(),libc::O_RDONLY,0)?;
        let m = f.metadata()?;
        if !m.is_file() || m.nlink()!=1 || m.uid()!=self.writer || m.gid()!=self.group ||
            m.mode() & 0o7777 != 0o640 || m.len()==0 || m.len()>MAX as u64 {
            return Ok(None);
        }
        let mut raw = String::new();
        f.take((MAX+1) as u64).read_to_string(&mut raw)?;
        Ok(if raw.len()!=m.len() as usize {None} else {parse(&raw,time()?)})
    }

    pub fn read(&self) -> Status { self.read_inner().ok().flatten().unwrap_or(Status::Unavailable) }

    pub fn publish(&self, status: Status) -> io::Result<()> {
        if uid()!=self.writer || !matches!(status,Status::Pending|Status::Checking|Status::Degraded) {
            return Err(invalid());
        }
        let d = self.directory()?;
        let tmp=CString::new("control.status.next").unwrap();
        let final_name=CString::new("control.status").unwrap();
        let mut f=Self::open(&d,&tmp,libc::O_WRONLY|libc::O_EXCL|libc::O_CREAT,0o600)?;
        let result=(|| {
            let stamp=time()?;
            writeln!(f,"mr-control-v1 offline-lab {} {stamp}",status.key())?;
            let m=f.metadata()?;
            if m.uid()!=self.writer || m.gid()!=self.group || unsafe {libc::fchmod(f.as_raw_fd(),0o640)}!=0 {
                return Err(invalid());
            }
            f.sync_all()?;
            if unsafe {libc::renameat(d.as_raw_fd(),tmp.as_ptr(),d.as_raw_fd(),final_name.as_ptr())}!=0 {
                return Err(io::Error::last_os_error());
            }
            d.sync_all()
        })();
        if result.is_err() {
            unsafe {libc::unlinkat(d.as_raw_fd(),tmp.as_ptr(),0);}
        }
        result
    }
}
