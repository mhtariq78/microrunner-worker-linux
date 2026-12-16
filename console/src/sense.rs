use std::{fs, os::unix::fs::PermissionsExt, path::Path};

#[derive(Debug)]
pub struct Host {
    pub distro: String,
    pub environment: &'static str,
    pub arch: &'static str,
    pub threads: Option<usize>,
    pub memory_mib: Option<(u64, u64)>,
    pub cgroup_v2: bool,
    pub podman_detected: bool,
    pub kvm_device_present: bool,
}

pub fn safe_text(value: &str) -> String {
    value.trim_matches('"').chars()
        .filter(|c| c.is_ascii_graphic() || *c == ' ')
        .take(65).collect()
}

fn distro(content: &str) -> String {
    content.lines().find_map(|line| line.strip_prefix("PRETTY_NAME="))
        .map(safe_text).filter(|name| !name.is_empty())
        .unwrap_or_else(|| "Linux (distribution not reported)".into())
}

fn meminfo(content: &str) -> Option<(u64, u64)> {
    let field = |prefix: &str| {
        let mut row = content.lines().find_map(|line| line.strip_prefix(prefix))?
            .split_whitespace();
        let number: u64 = row.next()?.parse().ok()?;
        (row.next()? == "kB").then_some(number)
    };
    let (total, available) = (field("MemTotal:")?, field("MemAvailable:")?);
    (total > 0 && available <= total).then_some((available / 1024, total / 1024))
}

fn environment(release: &str) -> &'static str {
    let release = release.to_ascii_lowercase();
    if release.contains("wsl2") { "WSL 2" }
    else if release.contains("microsoft") { "WSL (version unverified)" }
    else { "Linux (native kernel or VM)" }
}

fn executable_at(path: &Path) -> bool {
    fs::metadata(path).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
}

pub fn collect() -> Host {
    let read = |p: &str| fs::read_to_string(p).unwrap_or_default();
    Host {
        distro: distro(&read("/etc/os-release")),
        environment: environment(&read("/proc/sys/kernel/osrelease")),
        arch: std::env::consts::ARCH,
        threads: std::thread::available_parallelism().ok().map(|n| n.get()),
        memory_mib: meminfo(&read("/proc/meminfo")),
        cgroup_v2: Path::new("/sys/fs/cgroup/cgroup.controllers").is_file(),
        podman_detected: ["/usr/bin/podman", "/usr/local/bin/podman"]
            .iter().any(|p| executable_at(Path::new(p))),
        kvm_device_present: Path::new("/dev/kvm").exists(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_available_memory_and_rejects_invalid_values() {
        assert_eq!(meminfo("MemTotal: 4096 kB\nMemAvailable: 2048 kB\n"), Some((2, 4)));
        assert_eq!(meminfo("MemTotal: 4096 kB\nMemFree: 2048 kB\n"), None);
        assert_eq!(meminfo("MemTotal: 4096 kB\nMemAvailable: 8192 kB\n"), None);
        assert_eq!(meminfo("MemTotal: 4096 KiB\nMemAvailable: 2048 kB\n"), None);
    }

    #[test]
    fn safe_banner_and_conservative_wsl_detection() {
        assert_eq!(distro("PRETTY_NAME=\"Debian GNU/Linux 13\""), "Debian GNU/Linux 13");
        assert!(!safe_text("Debian\x1b\n").contains('\x1b'));
        assert_eq!(environment("6.6.1-microsoft-standard-WSL2"), "WSL 2");
        assert_eq!(environment("4.4.0-Microsoft"), "WSL (version unverified)");
        assert_eq!(environment("6.12-amd64"), "Linux (native kernel or VM)");
    }
}
