use std::{fs, io};
fn text(path:&str)->io::Result<String>{fs::read_to_string(path)}
fn main()->Result<(),Box<dyn std::error::Error>>{
    let status=text("/proc/self/status")?;
    let field=|key:&str|status.lines().find_map(|s|s.strip_prefix(key)).map(str::trim);
    if field("Uid:").and_then(|v|v.split_whitespace().nth(1))!=Some("65532")
        || field("CapEff:")!=Some("0000000000000000")
        || field("NoNewPrivs:")!=Some("1"){
        return Err("unexpected uid, capabilities, or privilege policy".into());
    }
    let dev=text("/proc/net/dev")?;
    let mut ifaces=dev.lines().filter_map(|line|line.split_once(':').map(|p|p.0.trim()));
    if ifaces.any(|name|name!="lo"){return Err("network interface other than loopback".into());}
    let mount=text("/proc/self/mountinfo")?;
    if !mount.lines().filter_map(|line|{
        let parts=line.split_whitespace().collect::<Vec<_>>();
        (parts.get(4)==Some(&"/")).then(||parts.get(5).copied().unwrap_or(""))
    }).any(|opts|opts.split(',').any(|v|v=="ro")){return Err("root filesystem not read-only".into());}
    if text("/sys/fs/cgroup/memory.max")?.trim()!="67108864"
        || text("/sys/fs/cgroup/pids.max")?.trim()!="32" {
        return Err("resource ceilings differ from the declared fixture policy".into());
    }
    println!("MR_ROOTLESS_PODMAN_FIXTURE_OK");
    Ok(())
}
