//! Open the native Worker UI only on explicit request from a Debian VT.
use std::{io, path::Path, process::{Command,ExitStatus}};

const UNIT: &str = "microrunner-tauri-ui.service";

fn local_vt(path: &Path) -> bool {
    path.parent() == Some(Path::new("/dev"))
        && path.file_name().and_then(|v|v.to_str()).is_some_and(|n|
            matches!(n, "tty1"|"tty2"|"tty3"|"tty4"|"tty5"|"tty6"|"tty7"))
}

fn start_with<F>(root: bool, terminal: Option<&Path>, start: F) -> io::Result<()>
where F: FnOnce() -> io::Result<ExitStatus> {
    if !terminal.is_some_and(local_vt) {
        return Err(io::Error::other("Run mr-worker shell at the Debian VM's text console. This command does not change the console over SSH."));
    }
    if !root { return Err(io::Error::new(io::ErrorKind::PermissionDenied, "Run sudo mr-worker shell at the Debian text console.")); }
    if !start()?.success() {
        return Err(io::Error::other("The Worker window did not start. Check microrunner-tauri-ui.service."));
    }
    Ok(())
}

pub(crate) fn open() -> io::Result<()> {
    let terminal=std::fs::read_link("/proc/self/fd/0").ok();
    // systemd opens the configured local VT; the window service itself runs unprivileged.
    start_with(unsafe {libc::geteuid()}==0, terminal.as_deref(), || {
        print_url(false);
        Command::new("/usr/bin/systemctl").args(["start", UNIT]).status()
    })
}

fn access_args(args:&[String])->bool {
    match args {
        [action] => matches!(action.as_str(),"pair"|"pair-admin"|"list"|"ssh-pair"|"ssh-list"|"ssh-stop"),
        [action,device] => (action=="revoke" && (12..=64).contains(&device.len()) &&
            device.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))) || (action=="ssh-revoke" && device.len()==16 && device.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))),
        _=>false
    }
}

pub(crate) fn access(args:&[String])->io::Result<()> {
    use std::os::unix::fs::MetadataExt;
    let terminal=std::fs::read_link("/proc/self/fd/0").ok();
    if unsafe {libc::geteuid()}!=0 || !terminal.as_deref().is_some_and(local_vt) {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied,"Use sudo mr-worker access at the local Debian text console."));
    }
    if !access_args(args){return Err(io::Error::other("Use access pair, pair-admin, list, revoke DEVICE, ssh-pair, ssh-list, ssh-revoke DEVICE or ssh-stop."))}
    let path=Path::new("/usr/libexec/microrunner/worker-admin-access.py");
    let meta=path.symlink_metadata()?;
    if !meta.is_file()||meta.uid()!=0||meta.mode()&0o022!=0||path.canonicalize()?!=path {
        return Err(io::Error::other("Untrusted installed pairing command."));
    }
    if !Command::new("/usr/bin/python3").args(["-I","-B"]).arg(path).args(args).status()?.success() {
        return Err(io::Error::other("Local Worker access command did not complete."));
    }
    Ok(())
}

const HTTPS_UNIT: &str = "microrunner-worker-ui-https.service";
const HTTPS_ENV: &str = "/etc/microrunner/https-ui/gateway.env";

fn parse_endpoint(text: &str) -> Option<(String,std::net::Ipv4Addr)> {
    let mut host=None;
    let mut bind=None;
    for line in text.lines() {
        let l=line.trim();
        if l.starts_with('#')||l.is_empty(){continue}
        let Some((key,value))=l.split_once('=') else {return None};
        match key {
            "MR_WORKER_HTTPS_HOSTNAME" if host.is_none() && crate::https::dns_name(value)=>host=Some(value.to_owned()),
            "MR_WORKER_HTTPS_BIND" if bind.is_none()=>bind=Some(value.parse().ok().filter(|ip|crate::https::private_bind(*ip))?),
            _=>return None,
        }
    }
    Some((host?,bind?))
}
fn live_url() -> Option<String> {
    use std::{os::unix::fs::MetadataExt, time::Duration, net::{SocketAddr,SocketAddrV4,TcpStream}};
    let p=Path::new(HTTPS_ENV);
    let m=p.symlink_metadata().ok()?;
    if !m.is_file()||m.uid()!=0||m.mode()&0o022!=0||m.len()>1024 {return None}
    let (host,bind)=parse_endpoint(&std::fs::read_to_string(p).ok()?)?;
    if !Command::new("/usr/bin/systemctl").args(["is-active","--quiet",HTTPS_UNIT]).status().ok()?.success(){return None}
    let _probe=TcpStream::connect_timeout(&SocketAddr::V4(SocketAddrV4::new(bind,18799)),Duration::from_millis(700)).ok()?;
    Some(format!("https://{host}:18799/"))
}
pub(crate) fn print_url(quiet: bool) {
    match live_url() {
        Some(url)=>println!("Worker browser console: {url}"),
        None if !quiet=>println!("Worker browser console: HTTPS not active or not configured."),
        None=>{}
    }
}


#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::process::ExitStatusExt;
    #[test] fn rejects_remote_and_unprivileged_without_starting() {
        for input in [None,Some(Path::new("/dev/pts/1")),Some(Path::new("/dev/ttyS0"))] {
            assert!(start_with(true,input,||panic!("remote start")).is_err());
        }
        assert!(start_with(false,Some(Path::new("/dev/tty2")),||panic!("unprivileged start")).is_err());
    }
    #[test] fn url_config_accepts_only_one_private_address_and_literal_dns_name() {
        let good="MR_WORKER_HTTPS_BIND=192.168.5.2\nMR_WORKER_HTTPS_HOSTNAME=worker.local.test\n";
        assert_eq!(parse_endpoint(good).unwrap().0,"worker.local.test");
        assert!(parse_endpoint(&format!("{good}MR_WORKER_HTTPS_HOSTNAME=duplicate.test")).is_none());
        assert!(parse_endpoint(&good.replace("192.168.5.2","8.8.8.8")).is_none());
        assert!(parse_endpoint(&good.replace("worker.local.test","$(command)")).is_none());
    }
    #[test] fn access_allows_only_explicit_device_actions() {
        let args=|s:&str|s.split_whitespace().map(str::to_owned).collect::<Vec<_>>();
        for input in ["pair","pair-admin","list","revoke 0123456789ab","ssh-pair","ssh-list","ssh-stop","ssh-revoke 0123456789abcdef"]{assert!(access_args(&args(input)))}
        for input in ["","pair --force","revoke /etc/passwd","revoke DEADBEEF0123","ssh"]{assert!(!access_args(&args(input)))}
    }
    #[test] fn explicit_vt_start_reports_failure() {
        assert!(start_with(true,Some(Path::new("/dev/tty1")),||Ok(ExitStatus::from_raw(0))).is_ok());
        assert!(start_with(true,Some(Path::new("/dev/tty1")),||Ok(ExitStatus::from_raw(1<<8))).is_err());
    }
}
