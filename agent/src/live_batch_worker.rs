//! Root-owned release grants for the real batch service; default off.
use crate::{batch_release_manifest as release_v2,artifact_podman::QualifiedOci,kamaji_batch_handoff::{self as handoff,BatchAdmission,HttpsExchange,Outcome,WorkerBatch},
    podman_claim::Scope,rootless_batch_renderer::{RootlessArtifactEngine,live_recipe_available},runtime_admission::{AdmissionMode,Evidence,Inputs,Lane},service_catalog};
use ring::{digest,signature::{self,Ed25519KeyPair,KeyPair}};
use serde::Deserialize;
use std::{cell::Cell,fs::{self,OpenOptions},io::{self,Read},os::unix::fs::{MetadataExt,OpenOptionsExt},path::{Path,PathBuf}};
use zeroize::Zeroizing;
const SETTINGS:&str="/etc/microrunner/worker-batch-trust.json";
const GRANTS:&str="/etc/microrunner/worker-batch-grants";
const ENROLLED:&str="/var/lib/mr-vps-preview";
const AUTH:&[u8]=b"microrunner-worker-batch-authorization-v1\0";
const QUAL:&[u8]=b"microrunner-worker-batch-qualification-v1\0";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Trust {schema:u8,worker:String,build:String,kamaji:String,operator:String,qualifier:String,grants:Vec<String>}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct TrustV2 {schema:u8,worker:String,build:String,kamaji:String,operator:String,qualifier:String,approved_scopes:Vec<release_v2::Scope>}
enum TrustProfile { Pilot(Trust), Release(TrustV2) }
impl TrustProfile {
    fn parse(raw:&[u8])->io::Result<Self> {
        let schema=serde_json::from_slice::<serde_json::Value>(raw).ok().and_then(|v|v["schema"].as_u64());
        match schema {
            Some(1)=>serde_json::from_slice(raw).map(Self::Pilot).map_err(|_|err("Invalid worker trust settings")),
            Some(2)=>serde_json::from_slice(raw).map(Self::Release).map_err(|_|err("Invalid release trust settings")),
            _=>Err(err("Unknown trust profile schema"))
        }
    }
    fn identity(&self)->(&str,&str,&str,&str,&str) {
        match self {
            Self::Pilot(t)=>(&t.worker,&t.build,&t.kamaji,&t.operator,&t.qualifier),
            Self::Release(t)=>(&t.worker,&t.build,&t.kamaji,&t.operator,&t.qualifier),
        }
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Enrollment{worker_id:String,credential:String}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Control{scope:String,state:String,observed:u64,dispatch_enabled:bool,runtime_qualified:bool}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct GrantRecord{schema:u8,environment:String,worker:String,build:String,service:String,variant:String,
    manifest:String,release:String,image:String,memory_mib:u32,cpu_milli:u32,seconds:u32,valid_from:u64,expires_at:u64}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Signed{record:String,authorization:String,qualification:String}
struct Grant{record:GrantRecord,path:PathBuf,digest:String,binding:String}

fn err(s:&'static str)->io::Error{io::Error::other(s)}
fn sha(b:&[u8])->String{digest::digest(&digest::SHA256,b).as_ref().iter().map(|n|format!("{n:02x}")).collect()}
fn is_hex(s:&str,n:usize)->bool{s.len()==n&&s.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))}
fn decode(s:&str,n:usize)->io::Result<Vec<u8>>{
    if !is_hex(s,n*2){return Err(err("Invalid signing data"))}
    (0..s.len()).step_by(2).map(|i|u8::from_str_radix(&s[i..i+2],16).map_err(|_|err("Invalid signing data"))).collect()
}
fn pin(s:&str)->io::Result<[u8;32]>{decode(s,32)?.try_into().map_err(|_|err("Invalid signer pin"))}
fn word(s:&str)->bool{!s.is_empty()&&s.len()<=64&&s.as_bytes()[0].is_ascii_lowercase()
    &&s.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-'||b==b'_')}

fn read(path:&Path,owner:u32,private:bool,limit:u64)->io::Result<Vec<u8>>{
    if !path.is_absolute()||path.canonicalize()?.as_path()!=path{return Err(err("Unsafe state path"))}
    for parent in path.parent().ok_or_else(||err("No state directory"))?.ancestors(){
        let m=fs::symlink_metadata(parent)?;
        if !m.is_dir()||m.mode()&0o022!=0||(m.uid()!=0&&(!private||m.uid()!=owner)){
            return Err(err("Untrusted state directory"))
        }
    }
    let f=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NOCTTY|libc::O_NONBLOCK|libc::O_CLOEXEC).open(path)?;
    let m=f.metadata()?;
    if !m.is_file()||m.uid()!=owner||m.nlink()!=1||m.len()>limit
        ||(private&&m.mode()&0o777!=0o600)||(!private&&m.mode()&0o022!=0){return Err(err("Unsafe state file"))}
    let mut out=Vec::new();f.take(limit+1).read_to_end(&mut out)?;
    if out.len()>limit as usize {return Err(err("State file too large"))}
    Ok(out)
}

fn validate(raw:&[u8],t:&Trust,operator:&[u8;32],qualifier:&[u8;32],now:u64)->io::Result<GrantRecord>{
    if operator==qualifier{return Err(err("Grant signers must be independent"))}
    let signed:Signed=serde_json::from_slice(raw).map_err(|_|err("Invalid signed grant"))?;
    let bytes=signed.record.as_bytes();
    for (key,domain,sig) in [(operator,AUTH,&signed.authorization),(qualifier,QUAL,&signed.qualification)] {
        signature::UnparsedPublicKey::new(&signature::ED25519,key).verify(&[domain,bytes].concat(),&decode(sig,64)?)
            .map_err(|_|err("Grant signature rejected"))?;
    }
    let r:GrantRecord=serde_json::from_slice(bytes).map_err(|_|err("Invalid grant"))?;
    if r.schema!=1||r.environment!="live"||r.worker!=t.worker||r.build!=t.build||!word(&r.service)||!word(&r.variant)
        ||(r.service=="image-reducer"&&r.variant!="still-image-to-png-v1")
        ||!is_hex(&r.manifest,64)||!is_hex(&r.release,64)||!r.image.strip_prefix("sha256:").is_some_and(|v|is_hex(v,64))
        ||!(32..=4096).contains(&r.memory_mib)||!(100..=2000).contains(&r.cpu_milli)||!(1..=55).contains(&r.seconds)
        ||r.valid_from>now||r.expires_at<=now||r.expires_at>r.valid_from.saturating_add(900){
        return Err(err("Grant rejected for scope, limits, or time"))
    }
    Ok(r)
}

struct Authority<'a>{uid:u32,trust_sha:String,grants:&'a[Grant],samples:Cell<(u64,u8)>}
impl Authority<'_>{
    fn fresh(&self,at:u64)->u8{
        let r=read(&Path::new(ENROLLED).join("live-preview-status.json"),self.uid,true,1024).ok()
            .and_then(|v|serde_json::from_slice::<Control>(&v).ok());
        let Some(r)=r.filter(|r|r.scope=="live-vps-preview"&&r.state=="checking"&&r.observed>0
            &&r.observed<=at&&at-r.observed<40&&!r.dispatch_enabled&&!r.runtime_qualified)else{
            self.samples.set((at,0));return 0;
        };
        let (previous,count)=self.samples.get();
        if r.observed>previous{let n=if r.observed-previous>=40{1}else{count.saturating_add(1).min(2)};
            self.samples.set((r.observed,n));n
        } else {count}
    }
}
impl BatchAdmission for Authority<'_>{
    fn evidence(&self,s:&Scope<'_>,at:u64)->Option<Inputs<'_>>{
        if sha(&read(Path::new(SETTINGS),0,false,32768).ok()?)!=self.trust_sha{return None}
        let mut set=self.grants.iter().filter(|g|{
            let r=&g.record;
            (r.service.as_str(),r.variant.as_str(),r.manifest.as_str(),r.release.as_str())==
                (s.service,s.variant,s.manifest_sha256,s.release_sha256)
        });
        let g=set.next()?;
        if set.next().is_some()||sha(&read(&g.path,0,false,release_v2::MAX_ENVELOPE as u64).ok()?)!=g.digest{return None}
        let r=&g.record;
        let lane=Lane{service:&r.service,variant:&r.variant,worker:&r.worker,build:&r.build,runtime_manifest:&r.manifest,release:&r.release};
        let e=Evidence{lane,valid_from:r.valid_from,expires_at:r.expires_at,mode:AdmissionMode::Released};
        let n=self.fresh(at);
        let mem=fs::read_to_string("/proc/meminfo").ok()?.lines().find_map(|l|l.strip_prefix("MemAvailable:"))?
            .split_whitespace().next()?.parse::<u64>().ok()?;
        if n<2 || mem<(u64::from(r.memory_mib)+512)*1024
            || !live_recipe_available(Path::new("/var/lib/microrunner-batch-home"),&r.image) {return None}
        Some(Inputs{mode:AdmissionMode::Released,operator_opt_in:true,capacity_ok:mem>=(u64::from(r.memory_mib)+512)*1024,
            consecutive_checkins:n,control_fresh:n>=2,
            rootless_delegated:Path::new("/sys/fs/cgroup/cgroup.controllers").is_file()&&Path::new(&format!("/run/user/{}",self.uid)).is_dir(),
            expected:lane,qualification:Some(e),authorization:Some(e),now:at})
    }
}
fn executable_digest()->io::Result<String>{
    let mut f=fs::File::open("/proc/self/exe")?;
    let mut d=digest::Context::new(&digest::SHA256);
    let mut b=[0;65536];loop{let n=f.read(&mut b)?;if n==0{break}d.update(&b[..n]);}
    Ok(hex_digest(d.finish().as_ref()))
}
fn hex_digest(b:&[u8])->String{b.iter().map(|c|format!("{c:02x}")).collect()}

fn permitted_catalog(catalog:&std::collections::BTreeMap<String,service_catalog::Service>,r:&GrantRecord)->bool {
    catalog.get(&r.service).is_some_and(|x|x.owner==service_catalog::Owner::Batch&&!x.parked)
    || (r.service=="data-analytics" && r.variant=="closed-collection-summary-v1"
            && catalog.get(&r.service).is_some_and(|x|!x.parked))
}

fn normalized_release(t:&TrustV2,blob:&[u8],path:PathBuf,operator:&[u8;32],qualifier:&[u8;32],
                      worker_public:&[u8;32],server:&[u8;32],now:u64)->io::Result<Vec<Grant>>{
    if t.schema!=2 {return Err(err("Invalid release trust schema"))}
    let ctx=release_v2::Context{worker:&t.worker,build:&t.build,operator,qualifier,worker_public,
        kamaji_public:server,approved:&t.approved_scopes,now};
    let r=release_v2::verify(blob,&ctx).map_err(err)?;
    if r.scopes!=t.approved_scopes{return Err(err("Release set differs from local approved set"))}
    if r.worker!=t.worker || r.build!=t.build || r.valid_from>now || r.expires_at<=now {
        return Err(err("Release identity or validity changed"))
    }
    let blob_digest=sha(blob);
    Ok(r.scopes.into_iter().map(|s|Grant{
        record:GrantRecord{schema:2,environment:"live".into(),worker:r.worker.clone(),build:r.build.clone(),
            service:s.service,variant:s.variant,manifest:s.manifest,release:s.release,image:s.image,
            memory_mib:s.memory_mib,cpu_milli:s.cpu_milli,seconds:s.seconds,valid_from:r.valid_from,expires_at:r.expires_at},
        path:path.clone(),digest:blob_digest.clone(),binding:r.digest.clone()
    }).collect())
}

pub(crate) fn serve()->io::Result<()>{
    let uid=unsafe{libc::geteuid()};
    if uid==0{return Err(err("Run the Debian Worker as its dedicated unprivileged user"))}
    let raw=read(Path::new(SETTINGS),0,false,32768)?;
    let profile=TrustProfile::parse(&raw)?;
    let (worker,build,kamaji,op,qual)=profile.identity();
    if !is_hex(worker,32)||executable_digest()?!=build{
        return Err(err("Trust profile does not match this Worker build"))
    }
    let (server,operator,qualifier)=(pin(kamaji)?,pin(op)?,pin(qual)?);
    if server==operator||server==qualifier||operator==qualifier{return Err(err("Signer roles must be distinct"))}
    let enrolled=Path::new(ENROLLED);
    let identity=Zeroizing::new(read(&enrolled.join("enrollment.json"),uid,true,4096)?);
    let identity:Enrollment=serde_json::from_slice(&identity).map_err(|_|err("Invalid Worker enrollment"))?;
    let seed=Zeroizing::new(read(&enrolled.join("canary-ed25519.key"),uid,true,32)?);
    let key=Ed25519KeyPair::from_seed_unchecked(&seed).map_err(|_|err("Invalid enrolled key"))?;
    let public=key.public_key().as_ref();
    if identity.worker_id!=worker||&sha(public)[..32]!=worker||public==server||public==operator||public==qualifier{
        return Err(err("Worker enrollment does not match the trust profile"))
    }
    let (_,catalog)=service_catalog::load().map_err(err)?;
    let grants=match &profile {
        TrustProfile::Pilot(t)=>{
            if t.schema!=1||t.grants.len()!=1{return Err(err("Exactly one signed live pilot grant is required"))}
            let mut grants=Vec::new();
            for n in &t.grants{
                if !word(n){continue}
                let path=Path::new(GRANTS).join(format!("{n}.json"));
                let found=read(&path,0,false,8192).and_then(|blob|{
                    let record=validate(&blob,t,&operator,&qualifier,crate::now()?)?;
                    if !permitted_catalog(&catalog,&record){return Err(err("Not a permitted catalog batch service"))}
                    let signed:Signed=serde_json::from_slice(&blob).map_err(|_|err("Invalid signed grant"))?;
                    Ok(Grant{record,path,digest:sha(&blob),binding:sha(signed.record.as_bytes())})
                });
                match found {Ok(g)=>grants.push(g),Err(_)=>eprintln!("KAMAJI_BATCH_GRANT_HELD {n}")}
            }
            grants
        }
        TrustProfile::Release(t)=>{
            // Fixed basename and independently pinned root-owned scope list; never
            // select a path or acquire new signer pins from a network response.
            let path=Path::new(GRANTS).join("batch-release-v2.json");
            let blob=read(&path,0,false,release_v2::MAX_ENVELOPE as u64)?;
            let public:[u8;32]=public.try_into().map_err(|_|err("Invalid enrolled public key"))?;
            let grants=normalized_release(t,&blob,path,&operator,&qualifier,&public,&server,crate::now()?)?;
            if grants.iter().any(|g|!permitted_catalog(&catalog,&g.record)){return Err(err("Release includes unsupported catalog batch service"))}
            grants
        }
    };
    if grants.is_empty(){return Err(err("No signed live batch grants"))}
    if grants.iter().any(|g|g.binding!=grants[0].binding){return Err(err("Mixed manifest poll bindings"))}
    let scopes=grants.iter().map(|g|{let r=&g.record;Scope{service:&r.service,variant:&r.variant,
        manifest_sha256:&r.manifest,release_sha256:&r.release}}).collect::<Vec<_>>();
    let recipes=grants.iter().map(|g|{let r=&g.record;QualifiedOci{service:&r.service,variant:&r.variant,
        manifest:&r.manifest,release:&r.release,image_id:&r.image,memory_mib:r.memory_mib,cpu_milli:r.cpu_milli,seconds:r.seconds}})
        .collect::<Vec<_>>();
    let a=Authority{uid,trust_sha:sha(&raw),grants:&grants,samples:Cell::new((crate::now()?,0))};
    let fresh=||crate::now().ok().is_some_and(|x|a.fresh(x)>=2);
    let mut renderer=RootlessArtifactEngine{recipes:&recipes,home:"/var/lib/microrunner-batch-home".into(),permit_current:&fresh};
    let exchange=HttpsExchange::new("https://67.227.96.2",Zeroizing::new(identity.credential))
        .map_err(|_|err("Invalid Kamaji HTTPS settings"))?;
    let w=WorkerBatch{release_set:matches!(&profile,TrustProfile::Release(_)),grant_binding:Some(&grants[0].binding),worker,build,key:&key,kamaji_key:&server,
        reservation_dir:Path::new("/var/lib/microrunner-batch-custody"),scopes:&scopes};
    let mut last=None;
    handoff::supervise(&w,&a,&exchange,&mut renderer,||crate::now().map_err(|_|Outcome::AdmissionLost),||false,
        |code|{let text=format!("{code:?}");if last.as_deref()!=Some(text.as_str()){println!("KAMAJI_BATCH {text}");last=Some(text);}});
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::rand::SystemRandom;
    use serde_json::json;
    fn pair()->Ed25519KeyPair{
        let p=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        Ed25519KeyPair::from_pkcs8(p.as_ref()).unwrap()
    }
    #[test]
    fn v2_normalizes_two_recipes_under_one_shared_binding_and_requires_closed_scope_set(){
        let f:serde_json::Value=serde_json::from_str(include_str!("batch_release_manifest_fixture.json")).unwrap();
        let mut t:TrustV2=serde_json::from_value(json!({"schema":2,"worker":f["worker"],"build":f["build"],
            "kamaji":f["kamaji_public"],"operator":f["operator"],"qualifier":f["qualifier"],"approved_scopes":f["allowed"]})).unwrap();
        let op=pin(&t.operator).unwrap();let q=pin(&t.qualifier).unwrap();
        let w=pin(f["worker_public"].as_str().unwrap()).unwrap();let k=pin(&t.kamaji).unwrap();
        let raw=f["envelope"].as_str().unwrap().as_bytes();
        let path=PathBuf::from("/etc/microrunner/worker-batch-grants/batch-release-v2.json");
        let grants=normalized_release(&t,raw,path.clone(),&op,&q,&w,&k,1010).unwrap();
        assert_eq!(grants.len(),2);
        assert!(grants.iter().all(|g|g.binding==f["digest"].as_str().unwrap()&&g.path==path&&g.digest==sha(raw)));
        assert!(grants.iter().any(|g|g.record.service=="word-to-pdf"));
        t.approved_scopes.pop();
        assert!(normalized_release(&t,raw,path,&op,&q,&w,&k,1010).is_err());
    }
    #[test]
    fn live_approval_needs_two_independent_signatures_and_the_exact_environment() {
        let a=pair();let q=pair();
        let ak:&[u8;32]=a.public_key().as_ref().try_into().unwrap();
        let qk:&[u8;32]=q.public_key().as_ref().try_into().unwrap();
        let t=Trust{schema:1,worker:"1".repeat(32),build:"2".repeat(64),kamaji:"".into(),operator:"".into(),
            qualifier:"".into(),grants:vec![]};
        let mut record=json!({"schema":1,"environment":"live","worker":t.worker,"build":t.build,
            "service":"image-reducer","variant":"still-image-to-png-v1","manifest":"a".repeat(64),
            "release":"b".repeat(64),"image":format!("sha256:{}","c".repeat(64)),
            "memory_mib":256,"cpu_milli":1000,"seconds":20,"valid_from":95,"expires_at":110});
        let sign=|record:&serde_json::Value|{
            let v=record.to_string();
            json!({"record":v,"authorization":hex_digest(a.sign(&[AUTH,v.as_bytes()].concat()).as_ref()),
                "qualification":hex_digest(q.sign(&[QUAL,v.as_bytes()].concat()).as_ref())})
        };
        let envelope=sign(&record);
        assert!(validate(envelope.to_string().as_bytes(),&t,ak,qk,100).is_ok());
        assert!(validate(envelope.to_string().as_bytes(),&t,ak,ak,100).is_err());
        assert!(validate(envelope.to_string().as_bytes(),&t,ak,qk,110).is_err());
        record["environment"]=json!("stage");
        assert!(validate(sign(&record).to_string().as_bytes(),&t,ak,qk,100).is_err());
    }
}
