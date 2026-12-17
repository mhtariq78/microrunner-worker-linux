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

/// Built-in labels of reviewed Podman candidates, not an enrollment or eligibility catalog.
/// Media candidates have only local control-plane coverage in the review harness.
pub const PODMAN_REVIEW_CANDIDATES: &[(&str, &str)] = &[
    ("data-to-excel", "Data to Excel"),
    ("image-reducer", "Image Reducer"),
    ("static-web-hosting", "Static Web Hosting"),
    ("word-to-pdf", "Word to PDF"),
    ("text-chat", "Text Chat"),
    ("voice-call", "Voice Call"),
    ("video-call", "Video Call"),
    ("multimedia-messaging", "Multimedia Messaging"),
    ("group-text-chat", "Group Text Chat"),
    ("group-multimedia-chat", "Group Multimedia Chat"),
    ("group-voice-call", "Group Voice Call"),
    ("group-video-call", "Group Video Call"),
    ("screen-share", "Screen Share"),
    ("one-to-one-meetup", "One-to-One Meetup"),
    ("group-meetup", "Group Meetup"),
];

pub fn runtime_snapshot(host: &Host) -> String {
    let services = PODMAN_REVIEW_CANDIDATES.iter()
        .map(|(id, name)| format!(r#"{{"id":{},"name":{},"qualification":"unknown"}}"#, quote(id), quote(name)))
        .collect::<Vec<_>>().join(",");
    format!(r#"{{"runtime":"linux-podman","environment":{},"podman_detected":{},"cgroup_v2":{},"qualification":"unknown","verification_source":"none","services":[{}]}}"#,
        quote(host.environment),host.podman_detected,host.cgroup_v2,services)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quotes_host_strings_for_json() {
        assert_eq!(quote("a\"b\\c\n"), "\"a\\\"b\\\\c\\u000a\"");
    }
}
