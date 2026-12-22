//! Read-only preflight for the dedicated Tiny Linux host profile.
use crate::sense::Host;
use std::{
    fs::{self, OpenOptions},
    mem::MaybeUninit,
    os::{fd::AsRawFd, unix::fs::{FileTypeExt, MetadataExt, OpenOptionsExt}},
};

const CONFIG: &str = "/etc/microrunner";
const OPT_IN: &str = "/etc/microrunner/tiny-linux-dedicated.enabled";
const STORAGE: &str = "/var/lib/microrunner/virtualization";
const MIN_CPUS: usize = 4;
const TOTAL_MIB: u64 = 8192;
const AVAILABLE_MIB: u64 = 4096;
const DISK_GIB: u64 = 30;

pub struct VirtualizationPreflight {
    pub opted_in: bool,
    pub checks: [(&'static str, bool); 5],
}

impl VirtualizationPreflight {
    fn evaluate(opted_in: bool, hardware: bool, kvm: bool, cpus: Option<usize>,
                memory: Option<(u64, u64)>, storage_gib: Option<u64>) -> Self {
        Self { opted_in, checks: [
            ("Intel VT-x or AMD-V exposed to Debian", hardware),
            ("KVM API accessible to this process", kvm),
            ("At least 4 available CPU threads", cpus.is_some_and(|n| n >= MIN_CPUS)),
            ("At least 8 GiB OS-visible RAM with 4 GiB available",
             memory.is_some_and(|(available, total)| available >= AVAILABLE_MIB && total >= TOTAL_MIB)),
            ("Dedicated VM storage directory with 30 GiB free",
             storage_gib.is_some_and(|n| n >= DISK_GIB)),
        ] }
    }

    pub fn state(&self) -> &'static str {
        if !self.opted_in { "Off" }
        else if self.checks.iter().all(|(_, passed)| *passed) { "Preflight passed" }
        else { "Blocked" }
    }

    pub fn json(&self) -> String {
        let checks = self.checks.iter().map(|(label, passed)|
            format!(r#"{{"label":"{label}","passed":{passed}}}"#))
            .collect::<Vec<_>>().join(",");
        format!(r#"{{"opted_in":{},"state":"{}","checks":[{}],"qualified":false,"dispatch_enabled":false}}"#,
                self.opted_in, self.state(), checks)
    }
}

fn x86_virtualization_exposed(cpuinfo: &str) -> bool {
    cpuinfo.lines().filter_map(|line| line.split_once(':'))
        .filter(|(key, _)| key.trim() == "flags")
        .flat_map(|(_, flags)| flags.split_whitespace())
        .any(|flag| matches!(flag, "vmx" | "svm"))
}

fn trusted_root_entry(metadata: &fs::Metadata) -> bool {
    metadata.uid() == 0 && metadata.mode() & 0o022 == 0
}

fn opted_in() -> bool {
    fs::symlink_metadata(CONFIG).is_ok_and(|m| m.is_dir() && trusted_root_entry(&m))
        && fs::symlink_metadata(OPT_IN).is_ok_and(|m|
            m.is_file() && trusted_root_entry(&m) && m.nlink() == 1 && m.len() == 0)
}

fn kvm_usable() -> bool {
    // Inspect only. No KVM_CREATE_VM, container start, or privileged permission change.
    if !fs::symlink_metadata("/dev/kvm").is_ok_and(|m| m.file_type().is_char_device()) {
        return false;
    }
    let Ok(file) = OpenOptions::new().read(true).write(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open("/dev/kvm") else { return false; };
    if !file.metadata().is_ok_and(|m| m.file_type().is_char_device()) { return false; }
    // Linux KVM UAPI: _IO(0xAE, 0x00), API major version 12.
    unsafe { libc::ioctl(file.as_raw_fd(), 0xae00) == 12 }
}

fn available_storage_gib() -> Option<u64> {
    if fs::canonicalize(STORAGE).ok()?.as_os_str() != STORAGE ||
        !fs::symlink_metadata(STORAGE).ok()?.is_dir() {
        return None;
    }
    let mut result = MaybeUninit::<libc::statvfs>::uninit();
    // Fixed absolute, NUL-terminated location, not the host root filesystem by assumption.
    if unsafe { libc::statvfs(c"/var/lib/microrunner/virtualization".as_ptr(), result.as_mut_ptr()) } != 0 {
        return None;
    }
    let v = unsafe { result.assume_init() };
    if v.f_flag & libc::ST_RDONLY != 0 { return None; }
    u64::try_from(u128::from(v.f_bavail) * u128::from(v.f_frsize) / (1u128 << 30)).ok()
}

pub fn collect(host: &Host) -> VirtualizationPreflight {
    let hardware = host.arch == "x86_64" &&
        fs::read_to_string("/proc/cpuinfo").is_ok_and(|text| x86_virtualization_exposed(&text));
    VirtualizationPreflight::evaluate(opted_in(), hardware, hardware && kvm_usable(),
        host.threads, host.memory_mib, available_storage_gib())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_exact_virtualization_flags_are_detected() {
        assert!(x86_virtualization_exposed("flags : fpu svm\n"));
        assert!(x86_virtualization_exposed("flags : vmx fpu\n"));
        assert!(!x86_virtualization_exposed("model name : vmx\nflags : vmx_fake\n"));
    }
    #[test]
    fn opt_in_never_qualifies_or_enables_dispatch() {
        let state = |selected| VirtualizationPreflight::evaluate(selected, true, true,
            Some(4), Some((4096, 8192)), Some(30));
        assert_eq!(state(false).state(), "Off");
        assert_eq!(state(true).state(), "Preflight passed");
        let json = state(true).json();
        assert!(json.contains("\"qualified\":false"));
        assert!(json.contains("\"dispatch_enabled\":false"));
    }
    #[test]
    fn each_missing_or_low_prerequisite_blocks() {
        for case in [
            (false,true,Some(4),Some((4096,8192)),Some(30)),
            (true,false,Some(4),Some((4096,8192)),Some(30)),
            (true,true,Some(3),Some((4096,8192)),Some(30)),
            (true,true,Some(4),Some((4095,8192)),Some(30)),
            (true,true,Some(4),Some((4096,8191)),Some(30)),
            (true,true,Some(4),Some((4096,8192)),Some(29)),
            (true,true,None,None,None),
        ] {
            let (hw,kvm,cpu,ram,disk) = case;
            assert_eq!(VirtualizationPreflight::evaluate(true,hw,kvm,cpu,ram,disk).state(),"Blocked");
        }
    }
}