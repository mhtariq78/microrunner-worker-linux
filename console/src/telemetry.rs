//! Credential-free cumulative Linux measurements. Both UI transports use this.
//! Counter rates are calculated only between real samples, never fabricated.
use std::{fs,path::Path};
use super::quote;

fn num(raw:Option<&str>)->Option<u64>{raw?.parse().ok()}
fn uptime_ms(raw:&str)->Option<u64>{
    let value:f64=raw.split_whitespace().next()?.parse().ok()?;
    (value.is_finite()&&value>=0.0&&value<=1e10).then_some((value*1000.0).floor() as u64)
}
fn cpu(raw:&str)->Option<(u64,u64)>{
    let line=raw.lines().find(|l|l.starts_with("cpu "))?;
    // Guest time is already included in user and nice: do not double count.
    let vals=line.split_whitespace().skip(1).take(8).map(str::parse::<u64>).collect::<Result<Vec<_>,_>>().ok()?;
    if vals.len()!=8{return None}
    let total=vals.iter().try_fold(0u64,|sum,v|sum.checked_add(*v))?;
    let idle=vals[3].checked_add(vals[4])?;
    Some((total.checked_sub(idle)?,total))
}
fn memory(raw:&str)->Option<(u64,u64)>{
    let field=|key:&str|{
        let mut parts=raw.lines().find_map(|l|l.strip_prefix(key))?.split_whitespace();
        let n=num(parts.next())?;
        if parts.next()? != "kB" {return None}
        n.checked_mul(1024)
    };
    let total=field("MemTotal:")?;
    let avail=field("MemAvailable:")?;
    if total==0{return None} Some((total.checked_sub(avail)?,total))
}
fn boot_epoch(raw:&str)->Option<u64>{raw.lines().find_map(|l|l.strip_prefix("btime ")).and_then(|v|v.trim().parse().ok())}
fn json_num(n:Option<u64>)->String{n.map(|v|v.to_string()).unwrap_or_else(||"null".into())}
fn pair_json(pair:Option<(u64,u64)>)->String{
    pair.map(|(a,b)|format!("[{a},{b}]")).unwrap_or_else(||"null".into())
}
fn adapters(root:&Path)->Option<Vec<(String,u64,u64)>>{
    let entries=fs::read_dir(root).ok()?;
    let mut out=Vec::new();
    for entry in entries {
        let entry=entry.ok()?;
        let name=entry.file_name();let name=name.to_str()?;
        let p=entry.path();
        // Physical or virtual-machine hardware adapter, not loopback, veth, tunnel or bridge.
        if name=="lo"||!p.join("device").exists(){continue}
        if !name.bytes().all(|c|c.is_ascii_alphanumeric()||b"._-".contains(&c))||name.len()>20{return None}
        let state=fs::read_to_string(p.join("operstate")).ok()?;
        if state.trim()!="up"{continue}
        let read=|key:&str|fs::read_to_string(p.join("statistics").join(key)).ok()?.trim().parse::<u64>().ok();
        out.push((name.to_owned(),read("rx_bytes")?,read("tx_bytes")?));
        if out.len()>32{return None}
    }
    out.sort_by(|a,b|a.0.cmp(&b.0));Some(out)
}
pub struct Measurement{pub uptime_ms:Option<u64>,pub json:String}
pub fn collect()->Measurement{
    let read=|p:&str|fs::read_to_string(p).unwrap_or_default();
    let stat=read("/proc/stat");
    let uptime=uptime_ms(&read("/proc/uptime"));
    let network=adapters(Path::new("/sys/class/net")).filter(|n|!n.is_empty()).map(|rows|{
        let fields=rows.into_iter().map(|(name,rx,tx)|format!("[{},{rx},{tx}]",quote(&name))).collect::<Vec<_>>();
        format!("[{}]",fields.join(","))
    }).unwrap_or_else(||"null".into());
    let json=format!(r#"{{"schema":1,"boot_epoch":{},"uptime_ms":{},"cpu_ticks":{},"memory_bytes":{},"network_bytes":{}}}"#,
        json_num(boot_epoch(&stat)),json_num(uptime),pair_json(cpu(&stat)),pair_json(memory(&read("/proc/meminfo"))),network);
    Measurement{uptime_ms:uptime,json}
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn valid_kernel_counters(){
        assert_eq!(cpu("cpu 10 20 30 40 50 60 70 80 90 100\nbtime 123\n"),Some((270,360)));
        assert_eq!(memory("MemTotal: 4096 kB\nMemAvailable: 2048 kB\n"),Some((2097152,4194304)));
        assert_eq!(uptime_ms("12.345 10.0"),Some(12345));
        assert_eq!(boot_epoch("cpu 1 2\nbtime 123\n"),Some(123));
    }
    #[test] fn missing_or_invalid_is_unknown(){
        assert_eq!(cpu("cpu 1 2"),None);assert_eq!(memory("MemTotal: 1 kB\nMemAvailable: 2 kB"),None);
        assert_eq!(uptime_ms("NaN"),None);assert_eq!(uptime_ms("-1"),None);
        assert_eq!(adapters(Path::new("/nonexistent/.mr-network")),None);
    }
}
