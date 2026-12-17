//! Headless customer execution for pinned, stdin-only service images.
use super::{effective_uid,podman};
use std::{fs,io::{self,Read,Write},os::unix::fs::{MetadataExt,OpenOptionsExt},path::Path,
    process::{Command,Stdio},sync::mpsc,thread,time::{Duration,Instant,SystemTime,UNIX_EPOCH}};

const POLICY:&str="/etc/microrunner/customer-images.v1";
const MAX_POLICY:u64=8192;

fn hex(v:&str)->bool{v.len()==64&&v.bytes().all(|b|b.is_ascii_digit()||b"abcdef".contains(&b))}
struct Operation { input:u64, output:u64, args:&'static [&'static str] }
fn operation(service:&str,variant:&str)->Option<Operation>{
    match (service,variant){
        ("data-to-excel","closed-plain-xlsx-v1")=>Some(Operation{input:512*1024,output:1024*1024,args:&[]}),
        ("image-reducer","still-image-to-png-v1")=>Some(Operation{input:2*1024*1024,output:96*1024,args:&["--decode"]}),
        _=>None,
    }
}

fn policy_row<'a>(s:&'a str,want:[&str;4])->io::Result<&'a str>{
    let bad=||io::Error::new(io::ErrorKind::InvalidData,"customer image policy rejected");
    let mut found=None;
    let mut seen=std::collections::BTreeSet::new();
    for line in s.lines(){
        if line.is_empty()||line.starts_with('#'){continue}
        let parts:Vec<_>=line.split_ascii_whitespace().collect();
        let [service,variant,manifest,release,image]=parts.as_slice() else{return Err(bad())};
        if operation(service,variant).is_none()||!hex(manifest)||!hex(release)
            || !image.strip_prefix("sha256:").is_some_and(hex)||!seen.insert((*service,*variant)){
            return Err(bad())
        }
        if [*service,*variant,*manifest,*release]==want {found=Some(*image);}
    }
    found.ok_or_else(bad)
}

fn load_policy()->io::Result<String>{
    let safe=|m:&fs::Metadata|m.uid()==0&&m.mode()&0o022==0;
    for base in ["/etc","/etc/microrunner"] {
        let m=fs::symlink_metadata(base)?;
        if !m.is_dir()||!safe(&m){return Err(io::Error::other("untrusted customer policy directory"))}
    }
    // Linux O_NOFOLLOW and O_NONBLOCK; never read a symlink, device or FIFO.
    let f=fs::OpenOptions::new().read(true).custom_flags(0o400000|0o4000).open(POLICY)?;
    let m=f.metadata()?;
    if !m.is_file()||!safe(&m)||m.len()>MAX_POLICY{return Err(io::Error::other("untrusted customer image policy"))}
    let mut policy=String::new();
    f.take(MAX_POLICY+1).read_to_string(&mut policy)?;
    if policy.len() as u64>MAX_POLICY{return Err(io::Error::other("customer image policy too large"))}
    Ok(policy)
}

fn now()->io::Result<u64>{SystemTime::now().duration_since(UNIX_EPOCH).map(|t|t.as_secs()).map_err(io::Error::other)}
fn remaining(until:u64)->io::Result<Duration>{
    let t=until.saturating_sub(now()?);
    if !(1..=60).contains(&t){return Err(io::Error::other("customer lease outside execution window"))}
    Ok(Duration::from_secs(t))
}

fn limited_read<R:Read+Send+'static>(r:R,cap:u64)->mpsc::Receiver<io::Result<Vec<u8>>>{
    let (tx,rx)=mpsc::sync_channel(1);
    thread::spawn(move||{
        let mut b=Vec::new();
        let got=r.take(cap+1).read_to_end(&mut b).and_then(|_|{
            if b.len() as u64>cap{Err(io::Error::other("customer I/O limit exceeded"))}else{Ok(b)}
        });
        let _=tx.send(got);
    });
    rx
}

struct Engine<'a>{exe:&'a Path,home:&'a Path,run:&'a Path}
impl Engine<'_>{
    fn call(&self,args:&[&str],input:Option<Vec<u8>>,cap:u64,budget:Duration)->io::Result<(Option<i32>,Vec<u8>)>{
        let end=Instant::now()+budget;
        let mut c=Command::new(self.exe);
        c.args(["--remote=false","--cgroup-manager=cgroupfs","--runtime=/usr/bin/crun",
                "--storage-driver=vfs","--root"]).arg(self.home.join("containers-customer"))
            .arg("--runroot").arg(self.run.join("containers-customer")).args(args).current_dir("/")
            .env_clear().env("PATH","/usr/bin:/usr/sbin:/bin:/sbin").env("LC_ALL","C")
            .env("HOME",self.home).env("XDG_RUNTIME_DIR",self.run)
            .stdin(if input.is_some(){Stdio::piped()}else{Stdio::null()})
            .stdout(Stdio::piped()).stderr(Stdio::null());
        let mut child=c.spawn()?;
        if let Some(data)=input {
            let mut pipe=child.stdin.take().expect("piped stdin");
            thread::spawn(move||{let _=pipe.write_all(&data);});
        }
        let out=limited_read(child.stdout.take().expect("piped stdout"),cap);
        let status=loop{
            match child.try_wait(){
                Ok(Some(s))=>break s,
                Ok(None) if Instant::now()<end=>thread::sleep(Duration::from_millis(15)),
                _=>{let _=child.kill();let _=child.wait();return Err(io::Error::other("Podman command unfinished"))}
            }
        };
        let bytes=out.recv_timeout(end.saturating_duration_since(Instant::now()))
            .map_err(|_|io::Error::other("Podman output unfinished"))??;
        Ok((status.code(),bytes))
    }
}

fn delegated_group(s:&str)->Option<&str>{
    let path=s.trim_end_matches('\n').strip_prefix("0::/")?.strip_suffix("/manager")?;
    if !path.split('/').all(|p|p=="user@10001.service" || !p.is_empty() && p!="." && p!=".." &&
        p.bytes().all(|b|b.is_ascii_alphanumeric()||b"_.-".contains(&b))){return None;}
    let unit=path.rsplit('/').next()?.strip_prefix("microrunner-customer-")?.strip_suffix(".service")?;
    if unit.len()!=32||!unit.bytes().all(|b|b.is_ascii_digit()||b"abcdef".contains(&b)){return None}
    Some(path)
}

fn own_group()->io::Result<String>{
    let c=fs::read_to_string("/proc/self/cgroup")?;
    let path=delegated_group(&c).ok_or_else(||io::Error::other("dedicated customer cgroup required"))?;
    let base=Path::new("/sys/fs/cgroup").join(path);
    for (name,value) in [("cpu.max","100000 100000"),("memory.max","268435456"),
                         ("memory.swap.max","0"),("pids.max","96")] {
        if fs::read_to_string(base.join(name))?.trim()!=value {
            return Err(io::Error::other("customer cgroup limit mismatch"))
        }
    }
    let required=["cpu","memory","pids"];
    let available=fs::read_to_string(base.join("cgroup.controllers"))?;
    if !required.iter().all(|v|available.split_whitespace().any(|s|s==*v)){
        return Err(io::Error::other("customer cgroup is not delegated"))
    }
    fs::write(base.join("cgroup.subtree_control"),"+cpu +memory +pids")?;
    fs::create_dir(base.join("containers"))?;
    Ok(format!("/{path}/containers"))
}
pub(super) fn run(service:&str,variant:&str,manifest:&str,release:&str,deadline:&str)->io::Result<()>{
    let operation=operation(service,variant).ok_or_else(||io::Error::other("customer operation not implemented"))?;
    let until=deadline.parse().map_err(io::Error::other)?;
    remaining(until)?;
    let policy=load_policy()?;
    let image=policy_row(&policy,[service,variant,manifest,release])?;
    let uid=effective_uid(&fs::read_to_string("/proc/self/status")?)
        .filter(|&u|u==10001).ok_or_else(||io::Error::other("rootless service identity required"))?;
    if !Path::new("/sys/fs/cgroup/cgroup.controllers").is_file(){return Err(io::Error::other("cgroup v2 required"))}
    let group=own_group()?;
    let run=format!("/run/user/{uid}");
    let path=Path::new(&run);
    let home=Path::new("/home/mrjob");
    for p in [path,home]{
        let m=fs::symlink_metadata(p)?;
        if !m.is_dir()||m.uid()!=uid||m.mode()&0o777!=0o700 {
            return Err(io::Error::other("rootless runtime store not private"))
        }
    }
    let runtime=fs::symlink_metadata("/usr/bin/crun")?;
    if !runtime.is_file()||runtime.uid()!=0||runtime.mode()&0o6022!=0||runtime.mode()&0o111==0{
        return Err(io::Error::other("trusted OCI runtime unavailable"))
    }
    let exe=podman().ok_or_else(||io::Error::other("trusted Podman unavailable"))?;
    let engine=Engine{exe:&exe,home,run:path};
    let (status,info)=engine.call(&["info","--format",super::TEMPLATE],None,128,remaining(until)?.min(Duration::from_secs(4)))?;
    let arch=super::canonical_arch(std::env::consts::ARCH).ok_or_else(||io::Error::other("unsupported architecture"))?;
    if status!=Some(0)||super::validate_info(&info,arch)!=super::Probe::AwaitingFixture {
        return Err(io::Error::other("rootless Podman not ready"))
    }
    let (status,actual)=engine.call(&["image","inspect","--format","{{.Id}}|{{.Architecture}}",image],
        None,128,remaining(until)?.min(Duration::from_secs(4)))?;
    let actual=std::str::from_utf8(&actual).map_err(io::Error::other)?.trim();
    if status!=Some(0)||actual.strip_prefix("sha256:").unwrap_or(actual)!=format!("{}|{arch}",&image[7..]) {
        return Err(io::Error::other("pinned local image does not match"))
    }
    let raw=limited_read(io::stdin(),operation.input).recv_timeout(remaining(until)?)
        .map_err(|_|io::Error::other("customer input unfinished"))??;
    if raw.is_empty(){return Err(io::Error::other("empty customer input"))}
    let mut nonce=[0u8;16];fs::File::open("/dev/urandom")?.read_exact(&mut nonce)?;
    let name=format!("mr-customer-{}",nonce.iter().map(|b|format!("{b:02x}")).collect::<String>());
    let budget=remaining(until)?;
    let timeout=budget.as_secs().saturating_sub(2);
    if timeout==0{return Err(io::Error::other("insufficient lease for cleanup"))}
    let timeout_arg=format!("--timeout={timeout}");
    let mut args=vec!["run","--rm","--interactive","--name",&name,"--pull=never",&timeout_arg,
        "--network=none","--read-only","--cap-drop=all","--security-opt=no-new-privileges",
        "--user=65532:65532","--cpus=1","--memory=128m","--memory-swap=128m","--pids-limit=32",
        "--cgroupns=private","--cgroup-parent",&group,"--log-driver=none",image];
    args.extend_from_slice(operation.args);
    let result=engine.call(&args,Some(raw),operation.output,Duration::from_secs(timeout));
    // Check cleanup even when the renderer timed out or returned no bytes.
    if engine.call(&["rm","--force","--time=0","--ignore",&name],None,128,Duration::from_secs(4))?.0!=Some(0)
        || engine.call(&["container","exists",&name],None,128,Duration::from_secs(3))?.0!=Some(1){
        return Err(io::Error::other("customer container cleanup unverified"))
    }
    let (exit,out)=result?;
    remaining(until)?;
    if exit!=Some(0)||out.is_empty(){return Err(io::Error::other("customer renderer rejected input"))}
    io::stdout().lock().write_all(&out)
}

#[cfg(test)]
mod tests{
    use super::*;
    #[test]fn exact_contract_release_and_digest_only(){
        let m="a".repeat(64); let r="b".repeat(64); let image=format!("sha256:{}","c".repeat(64));
        let ok=format!("data-to-excel closed-plain-xlsx-v1 {m} {r} {image}");
        assert_eq!(policy_row(&ok,["data-to-excel","closed-plain-xlsx-v1",&m,&r]).unwrap(),image);
        for wrong in [ok.replace(&r,&m),ok.replace(&image,"registry.example/anything:latest"),
                      format!("{ok}\n{ok}"),format!("{ok} --privileged")] {
            assert!(policy_row(&wrong,["data-to-excel","closed-plain-xlsx-v1",&m,&r]).is_err());
        }
        assert!(operation("word-to-pdf","unreviewed").is_none());
    }
    #[test]fn input_is_bounded_before_execution(){
        let got=limited_read(&b"more than four"[..],4).recv().unwrap();
        assert!(got.is_err());
        assert!(remaining(0).is_err());
        assert!(delegated_group("0::/system.slice/microrunner-customer-0123456789abcdef0123456789abcdef.service/manager").is_some());
        assert!(delegated_group("0::/system.slice/untrusted.service/manager").is_none());
        assert!(delegated_group("0::/user.slice/user-10001.slice/user@10001.service/app.slice/microrunner-customer-0123456789abcdef0123456789abcdef.service/manager").is_some());
        assert!(delegated_group("0::/user.slice/user-10001.slice/user@0.service/app.slice/microrunner-customer-0123456789abcdef0123456789abcdef.service/manager").is_none());
    }
}
