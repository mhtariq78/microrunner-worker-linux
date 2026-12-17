mod data_excel;
mod word_pdf;
mod customer;

use std::{fs, io::{self,Read}, path::{Path,PathBuf}, process::{Command,Stdio},
    sync::mpsc, thread, time::{Duration,Instant}};

const BUDGET: Duration = Duration::from_secs(8);
const MAX_INFO: u64 = 256;
const TEMPLATE: &str = "{{.Host.Security.Rootless}}|{{.Host.CgroupsVersion}}|{{.Host.Arch}}";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum Probe {
    UnsupportedArchitecture, IdentityUnavailable, RootExecution, CgroupUnavailable,
    PodmanMissing, PodmanUnavailable, ProbeTimeout, InvalidResponse,
    RootlessNotVerified, CgroupNotVerified, ArchitectureMismatch, AwaitingFixture,
}
impl Probe {
    fn reason(self) -> &'static str {
        match self {
            Self::UnsupportedArchitecture => "unsupported_architecture",
            Self::IdentityUnavailable => "effective_identity_unavailable",
            Self::RootExecution => "rootless_worker_required",
            Self::CgroupUnavailable => "cgroup_v2_not_found",
            Self::PodmanMissing => "podman_binary_not_found",
            Self::PodmanUnavailable => "local_podman_info_failed",
            Self::ProbeTimeout => "local_podman_info_timed_out",
            Self::InvalidResponse => "invalid_local_podman_info",
            Self::RootlessNotVerified => "podman_not_rootless",
            Self::CgroupNotVerified => "podman_cgroup_v2_not_verified",
            Self::ArchitectureMismatch => "podman_architecture_mismatch",
            Self::AwaitingFixture => "requires_isolated_fixture",
        }
    }

    fn json(self) -> String {
        let state = if self == Self::AwaitingFixture {"available_unverified"} else {"blocked"};
        format!(r#"{{"schema":1,"runtime":"linux-podman","state":"{state}","qualified":false,"reason":"{}"}}"#,self.reason())
    }
}
fn canonical_arch(arch: &str) -> Option<&'static str> {
    match arch {
        "x86_64" | "amd64" => Some("amd64"),
        "aarch64" | "arm64" => Some("arm64"),
        _ => None,
    }
}
fn validate_info(output: &[u8], expected_arch: &str) -> Probe {
    let Ok(line) = std::str::from_utf8(output) else {return Probe::InvalidResponse;};
    let mut fields = line.strip_suffix('\n').unwrap_or(line).split('|');
    let (Some(rootless),Some(cgroup),Some(arch),None) =
        (fields.next(),fields.next(),fields.next(),fields.next()) else {return Probe::InvalidResponse;};
    if !matches!(rootless,"true"|"false") {return Probe::InvalidResponse;}
    if rootless != "true" {return Probe::RootlessNotVerified;}
    if cgroup != "v2" {return Probe::CgroupNotVerified;}
    if canonical_arch(arch) != Some(expected_arch) {return Probe::ArchitectureMismatch;}
    Probe::AwaitingFixture
}
fn effective_uid(status: &str) -> Option<u32> {
    status.lines().find_map(|l| l.strip_prefix("Uid:"))?.split_whitespace().nth(1)?.parse().ok()
}
fn podman() -> Option<PathBuf> {
    use std::os::unix::fs::MetadataExt;
    for candidate in ["/usr/bin/podman", "/usr/local/bin/podman"] {
        let Ok(path) = fs::canonicalize(candidate) else {continue};
        if ![Path::new("/usr/bin"),Path::new("/usr/local/bin")].iter().any(|dir| path.parent()==Some(dir)) {continue;}
        let Ok(m)=fs::metadata(&path) else {continue};
        if m.is_file() && m.uid()==0 && m.mode() & 0o6022 == 0 && m.mode() & 0o111 != 0 {
            return Some(path);
        }
    }
    None
}
fn local_info(path: PathBuf) -> Result<Vec<u8>,Probe> {
    let mut child = Command::new(path).args(["--remote=false","info","--format",TEMPLATE])
        .env_remove("CONTAINER_HOST")
        .env_remove("CONTAINER_CONNECTION")
        .env_remove("DOCKER_HOST")
        .env_remove("CONTAINERS_CONF")
        .env_remove("CONTAINERS_CONF_OVERRIDE")
        .env_remove("CONTAINERS_STORAGE_CONF")
        .env_remove("LD_PRELOAD").env_remove("LD_LIBRARY_PATH").env_remove("LD_AUDIT")
        .env("PATH","/usr/bin:/usr/sbin:/bin:/sbin").env("LC_ALL","C")
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_|Probe::PodmanUnavailable)?;
    let Some(out)=child.stdout.take() else {
        let _=child.kill();let _=child.wait();return Err(Probe::PodmanUnavailable);
    };
    let (tx,rx)=mpsc::sync_channel(1);
    thread::spawn(move || {
        let mut bytes=Vec::new();
        let result=out.take(MAX_INFO+1).read_to_end(&mut bytes).map(|_|bytes);
        let _=tx.send(result);
    });
    let started=Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => break,
            Ok(Some(_)) => return Err(Probe::PodmanUnavailable),
            Ok(None) if started.elapsed()<BUDGET => thread::sleep(Duration::from_millis(40)),
            Ok(None) => {let _=child.kill();let _=child.wait();return Err(Probe::ProbeTimeout);}
            Err(_) => {let _=child.kill();let _=child.wait();return Err(Probe::PodmanUnavailable);}
        }
    }
    match rx.recv_timeout(BUDGET.saturating_sub(started.elapsed())) {
        Ok(Ok(bytes)) if bytes.len() as u64 <= MAX_INFO=>Ok(bytes),
        Ok(_) => Err(Probe::InvalidResponse),
        Err(mpsc::RecvTimeoutError::Timeout) => Err(Probe::ProbeTimeout),
        Err(_) => Err(Probe::PodmanUnavailable),
    }
}
fn probe() -> Probe {
    let Some(expected)=canonical_arch(std::env::consts::ARCH) else {return Probe::UnsupportedArchitecture;};
    match fs::read_to_string("/proc/self/status").ok().and_then(|s|effective_uid(&s)) {
        None=>return Probe::IdentityUnavailable, Some(0)=>return Probe::RootExecution, Some(_)=>{}
    }
    if !Path::new("/sys/fs/cgroup/cgroup.controllers").is_file() {return Probe::CgroupUnavailable;}
    let Some(exe)=podman() else {return Probe::PodmanMissing;};
    match local_info(exe) {Ok(output)=>validate_info(&output,expected),Err(reason)=>reason}
}
fn main() -> io::Result<()> {
    match std::env::args().skip(1).collect::<Vec<_>>().as_slice() {
        [v] if v=="probe" => {println!("{}",probe().json());Ok(())}
        [v,service] if v=="qualify" && service=="word-to-pdf" => word_pdf::qualify(),
        [v,service] if v=="qualify" && service=="data-to-excel" => data_excel::qualify(),
        #[cfg(feature="fixed-review-bridge")]
        [v,service] if v=="review-render-fixed" && service=="data-to-excel" => data_excel::review_render_fixed(),
        [v,service,variant,manifest,release,deadline] if v=="customer-run" =>
            customer::run(service,variant,manifest,release,deadline),
        [v] if v=="--version" => {println!("microrunner-podman {}",env!("CARGO_PKG_VERSION"));Ok(())}
        _ => Err(io::Error::new(io::ErrorKind::InvalidInput,"Use probe, qualify word-to-pdf, qualify data-to-excel, or --version. Customer dispatch requires a pinned operation and release.")),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn parses_effective_uid() {
        assert_eq!(effective_uid("Name:\ttest\nUid:\t90  1000  90  90\n"),Some(1000));
        assert_eq!(effective_uid("Uid:\t1000\n"),None);
    }
    #[test] fn accepts_expected_arch_without_qualifying() {
        let p=validate_info(b"true|v2|x86_64\n","amd64");
        assert_eq!(p,Probe::AwaitingFixture);
        assert_eq!(p.json(),r#"{"schema":1,"runtime":"linux-podman","state":"available_unverified","qualified":false,"reason":"requires_isolated_fixture"}"#);
        assert_eq!(validate_info(b"true|v2|aarch64", "arm64"),Probe::AwaitingFixture);
    }
    #[test] fn rejects_rootful_legacy_foreign_or_malformed() {
        for (bytes,expected) in [
            (&b"false|v2|amd64"[..],Probe::RootlessNotVerified),(&b"true|v1|amd64"[..],Probe::CgroupNotVerified),
            (&b"true|v2|arm64"[..],Probe::ArchitectureMismatch),(&b"true|v2|amd64|extra"[..],Probe::InvalidResponse),
            (&b"no|v2|amd64"[..],Probe::InvalidResponse),(&b"\xff|v2|amd64"[..],Probe::InvalidResponse),
        ] {assert_eq!(validate_info(bytes,"amd64"),expected);}
    }
}
