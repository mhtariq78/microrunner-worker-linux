pub mod setup;
pub mod sense;
pub mod telemetry;
pub mod operator_display;
pub mod virtualization_preflight;
use sense::Host;

fn quote(raw: &str) -> String {
    let mut out = String::from("\"");
    for c in raw.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if c < ' ' => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

pub mod kamaji_checkin_display;

pub fn worker_snapshot(host: &Host) -> String {
    worker_snapshot_with_control(host,microrunner_status_wire::Status::Unavailable)
}

/// Native and authenticated HTTPS viewers read identical credential-free check-in evidence.
pub fn worker_snapshot_for_viewer(host:&Host) -> String {
    let mut view=worker_snapshot(host);
    if let (Some(item),Some('}'))=(kamaji_checkin_display::read(),view.chars().last()) {
        view.pop();
        let verified=item.last_verified_epoch.map_or_else(||"null".into(),|stamp|stamp.to_string());
        view.push_str(&format!(r#","kamaji_checkin":{{"state":{},"last_verified_epoch":{}}}}}"#,quote(item.state),verified));
    }
    operator_display::merge_worker(view,operator_display::read())
}

pub fn worker_snapshot_with_control(host:&Host, status:microrunner_status_wire::Status) -> String {
    let ram = host.memory_mib.map(|(a,t)| format!("{a} MiB available of {t} MiB"))
        .unwrap_or_else(|| "RAM not measured".into());
    let info = format!("{} | {} | {} | {}", host.distro, host.environment, host.arch, ram);
    let measured=telemetry::collect();
    let uptime=measured.uptime_ms.map(|n|(n/1000).to_string()).unwrap_or_else(||"null".into());
    format!(r#"{{"capabilities":{{}},"pairing":{{"linked":false,"status":{}}},"control":{{"state":{},"production":false,"dispatch_enabled":false,"dispatch_reported":false}},"services":{{"rows":[],"known":false}},"network":{{"profiles":[],"known":false,"status":"Tunnel state not reported"}},"jobs":{{"history":"","status":"Job engine not connected"}},"health":{{"local":{},"uptime_seconds":{}}},"host_telemetry":{}}}"#, quote(status.label()), quote(status.key()), quote(&info),uptime,measured.json)
}

pub fn runtime_snapshot(host: &Host) -> String {
    let snapshot=format!(r#"{{"environment":{},"podman_detected":{},"cgroup_v2":{},"kvm_device_present":{},"qualification":"not_reported","tiny_linux":{}}}"#,
        quote(host.environment),host.podman_detected,host.cgroup_v2,host.kvm_device_present,
        virtualization_preflight::collect(host).json());
    operator_display::merge_runtime(snapshot,operator_display::read())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quotes_host_strings_for_json() {
        assert_eq!(quote("a\"b\\c\n"), "\"a\\\"b\\\\c\\u000a\"");
    }
}

fn worker_lan_ipv4() -> Vec<(String,std::net::Ipv4Addr)> {
    use std::{net::Ipv4Addr, ptr};
    let mut list = ptr::null_mut();
    // getifaddrs gives a list owned by libc; only inspect AF_INET entries.
    if unsafe { libc::getifaddrs(&mut list) } != 0 || list.is_null() {
        return Vec::new();
    }
    struct Interfaces(*mut libc::ifaddrs);
    impl Drop for Interfaces {
        fn drop(&mut self) { unsafe { libc::freeifaddrs(self.0) } }
    }
    let _guard = Interfaces(list);
    let mut addresses = Vec::new();
    let mut entry = list;
    while !entry.is_null() {
        let iface = unsafe { &*entry };
        let addr = iface.ifa_addr;
        if iface.ifa_flags & libc::IFF_UP as u32 != 0
            && !addr.is_null()
            && unsafe { (*addr).sa_family } == libc::AF_INET as libc::sa_family_t
        {
            let inet = unsafe { &*addr.cast::<libc::sockaddr_in>() };
            let ip = Ipv4Addr::from(inet.sin_addr.s_addr.to_ne_bytes());
            if ip.is_private() && !iface.ifa_name.is_null() {
                let name=unsafe { std::ffi::CStr::from_ptr(iface.ifa_name) };
                if let Ok(name)=name.to_str() { addresses.push((name.to_owned(),ip)); }
            }
        }
        entry = iface.ifa_next;
    }
    addresses.sort_unstable();
    addresses.dedup();
    addresses.truncate(16);
    addresses
}

pub fn system_snapshot(host: &Host) -> String {
    use std::{fs, mem::MaybeUninit};
    let load = fs::read_to_string("/proc/loadavg").ok().and_then(|value| {
        let mut parsed = value.split_whitespace().take(3).map(str::parse::<f64>);
        let levels = [parsed.next()?.ok()?, parsed.next()?.ok()?, parsed.next()?.ok()?];
        levels.iter().all(|n| n.is_finite() && *n >= 0.0).then(|| format!("[{},{},{}]", levels[0],levels[1],levels[2]))
    });
    let disk = {
        let mut result = MaybeUninit::<libc::statvfs>::uninit();
        // Static NUL-terminated pathname. The structure is read only on success.
        if unsafe { libc::statvfs(c"/".as_ptr(), result.as_mut_ptr()) } == 0 {
            let v = unsafe { result.assume_init() };
            let block = u128::from(v.f_frsize);
            format!(r#"{{"total_bytes":{},"available_bytes":{}}}"#, u128::from(v.f_blocks)*block, u128::from(v.f_bavail)*block)
        } else { "null".into() }
    };
    let mut links = Vec::new();
    let addresses=worker_lan_ipv4();
    if let Ok(dir) = fs::read_dir("/sys/class/net") {
        for entry in dir.take(32).flatten() {
            let name=entry.file_name();
            let Some(name)=name.to_str().filter(|n| !n.is_empty() && n.len()<=20 && n.bytes().all(|c| c.is_ascii_alphanumeric() || b".-_".contains(&c))) else { continue };
            let state = fs::read_to_string(entry.path().join("operstate")).ok();
            let state = match state.as_deref().map(str::trim) {
                Some("up") => "up", Some("down") => "down",
                Some("dormant") => "dormant", _ => "unknown",
            };
            let ip=addresses.iter().filter(|(device,_)| device==name).map(|(_,ip)| quote(&ip.to_string())).collect::<Vec<_>>().join(",");
            let wireless=entry.path().join("wireless").is_dir()||entry.path().join("phy80211").exists();
            links.push(format!(r#"{{"name":{},"link":{},"ipv4":[{}],"wireless":{}}}"#,quote(name),quote(state),ip,wireless));
        }
        links.sort();
    }
    let mem = host.memory_mib.map(|(a,t)|format!(r#"{{"available_mib":{a},"total_mib":{t}}}"#)).unwrap_or_else(|| "null".into());
    let cpu=host.threads.map(|n|n.to_string()).unwrap_or_else(||"null".into());
    format!(r#"{{"scope":"host","cpu_threads":{},"load_average":{},"memory":{},"root_filesystem":{},"interfaces":[{}],"lan_ipv4":[{}]}}"#,
        cpu,load.as_deref().unwrap_or("null"),mem,disk,links.join(","),addresses.iter().map(|(_,ip)| *ip).collect::<std::collections::BTreeSet<_>>().iter().map(|ip| quote(&ip.to_string())).collect::<Vec<_>>().join(","))
}
