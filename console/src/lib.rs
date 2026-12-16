pub mod sense;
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

pub fn worker_snapshot(host: &Host) -> String {
    let ram = host.memory_mib.map(|(a,t)| format!("{a} MiB available of {t} MiB"))
        .unwrap_or_else(|| "RAM not measured".into());
    let info = format!("{} | {} | {} | {}", host.distro, host.environment, host.arch, ram);
    format!(r#"{{"capabilities":{{}},"pairing":{{"linked":false,"status":"Enrollment not wired in this build"}},"services":{{"rows":[]}},"network":{{"profiles":[],"status":"No tunnel connected by this build"}},"jobs":{{"history":"","status":"Job engine not connected"}},"health":{{"local":{}}}}}"#, quote(&info))
}

pub fn runtime_snapshot(host: &Host) -> String {
    format!(r#"{{"environment":{},"podman_detected":{},"cgroup_v2":{},"kvm_device_present":{},"qualification":"not_run"}}"#,
        quote(host.environment),host.podman_detected,host.cgroup_v2,host.kvm_device_present)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quotes_host_strings_for_json() {
        assert_eq!(quote("a\"b\\c\n"), "\"a\\\"b\\\\c\\u000a\"");
    }
}
