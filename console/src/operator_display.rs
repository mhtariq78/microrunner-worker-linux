//! Bounded, credential-free, display-only evidence (no routing authority).
use serde::{Deserialize,Serialize};
use serde_json::{Value,json};
use std::{fs::{self,OpenOptions},io::Read,os::unix::fs::{MetadataExt,OpenOptionsExt},path::Path,time::{SystemTime,UNIX_EPOCH},collections::BTreeSet};
const ROOT:&str="/run/microrunner-ui-evidence";
const MAX:u64=32768;
const FRESH:u64=90;
const MAX_SAFE:u64=9007199254740991;
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct AgreementRow {id:String,label:String,eligible:bool,agreed:bool,reason:String}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Agreement {revision:u64,rows:Vec<AgreementRow>}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Lease {active:bool,expires_at:u64,server_time:u64,revision:u64}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Scope {service:String,variant:String,memory_mib:u32,cpu_milli:u32,seconds:u32}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Release {expires_at:u64,scopes:Vec<Scope>}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Job {job_id:String,service_id:String,runtime:String,queued_at:Option<u64>,assigned_at:Option<u64>,claimed_at:Option<u64>,finished_at:Option<u64>,outcome:String,verified:bool}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Admission {service:String,variant:String,state:String}
#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct ServerEvidence {observed:u64,authorization_until:u64,history:Option<Vec<Job>>,podman:Option<Vec<Admission>>}

#[derive(Deserialize,Serialize,Clone,Debug)]
#[serde(deny_unknown_fields)]
pub struct Display {schema:u8,worker:Option<String>,observed:u64,agreements:Option<Agreement>,lease:Option<Lease>,release:Option<Release>,#[serde(default)] evidence:Option<ServerEvidence>}
fn word(s:&str,max:usize)->bool{
    !s.is_empty()&&s.len()<=max&&s.as_bytes()[0].is_ascii_lowercase()&&s.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-')
}
fn text(s:&str,max:usize,empty:bool)->bool{s.chars().count()<=max&&(empty||!s.is_empty())&&!s.chars().any(char::is_control)}
fn ident(s:&str)->bool{s.len()==32&&s.bytes().all(|b|b.is_ascii_digit()||matches!(b,b'a'..=b'f'))}
fn parse(raw:&[u8],now:u64)->Option<Display>{
    if raw.len() as u64>MAX{return None}
    let mut v:Display=serde_json::from_slice(raw).ok()?;
    if v.schema!=1||v.observed==0||v.observed>now||now-v.observed>FRESH{return None}
    if !ident(v.worker.as_deref()?){return None}
    if let Some(a)=&v.agreements{
        let mut seen=BTreeSet::new();
        if a.revision>MAX_SAFE||a.rows.len()>48||a.rows.iter().any(|r|
            !word(&r.id,40)||!text(&r.label,72,false)||!text(&r.reason,256,true)||!seen.insert(&r.id)){return None}
    }
    if let Some(l)=&v.lease{
        if l.revision>MAX_SAFE||l.expires_at>MAX_SAFE||l.server_time>MAX_SAFE||l.server_time.abs_diff(v.observed)>300{return None}
    }
    if let Some(r)=&v.release{
        let mut keys=BTreeSet::new();
        if r.expires_at>now.saturating_add(604800)||r.scopes.is_empty()||r.scopes.len()>32||r.scopes.iter().any(|s|
            !matches!(s.service.as_str(),"image-reducer"|"word-to-pdf"|"synthetic-render"|"data-analytics")
            ||!word(&s.variant,64)||(s.service=="image-reducer"&&s.variant!="still-image-to-png-v1")
            ||(s.service=="data-analytics"&&s.variant!="closed-collection-summary-v1")
            ||!(32..=4096).contains(&s.memory_mib)||!(100..=2000).contains(&s.cpu_milli)||!(1..=55).contains(&s.seconds)
            ||!keys.insert((&s.service,&s.variant))){return None}
        if r.expires_at<=now{v.release=None}
    }
    if let Some(e)=&mut v.evidence {
        if e.observed==0||e.observed.abs_diff(v.observed)>300||e.authorization_until==0||e.authorization_until>MAX_SAFE{return None}
        if let Some(jobs)=&e.history{
            let mut ids=BTreeSet::new();
            if jobs.len()>40||jobs.iter().any(|j|!ident(&j.job_id)||!word(&j.service_id,64)||!ids.insert(&j.job_id)
                ||!matches!(j.runtime.as_str(),"linux-podman"|"standalone")
                ||!matches!(j.outcome.as_str(),"queued"|"running"|"success"|"failed"|"timed_out"|"cancelled"|"unconfirmed")
                ||(j.outcome=="success"&&!j.verified)||[j.queued_at,j.assigned_at,j.claimed_at,j.finished_at].iter().flatten().any(|n|*n==0||*n>e.observed.saturating_add(60))
                ||j.queued_at.is_none()||j.claimed_at.zip(j.finished_at).is_some_and(|(a,b)|a>b)){return None}
        }
        if let Some(p)=&e.podman{
            let mut keys=BTreeSet::new();
            if p.len()>64||p.iter().any(|s|!word(&s.service,64)||!word(&s.variant,64)||!keys.insert((&s.service,&s.variant))
              ||!matches!(s.state.as_str(),"eligible"|"held"|"unknown")){return None}
            // Signed-poll admission does not survive a stale observer sample.
            if now.abs_diff(e.observed)>=40{e.podman=None}
        }
    }

    Some(v)
}
fn allowed_uid(uid:u32)->bool{
    uid!=0&&fs::read_to_string("/etc/passwd").ok().is_some_and(|raw|raw.lines().any(|line|{
        let mut cols=line.split(':');
        let name=cols.next();
        let found=cols.nth(1).and_then(|s|s.parse::<u32>().ok());
        matches!(name,Some("microrunner-worker"|"mr-vps-preview"))&&found==Some(uid)
    }))
}
fn group_uid(gid:u32)->bool{
    gid!=0&&fs::read_to_string("/etc/group").ok().is_some_and(|raw|raw.lines().any(|line|{
        let mut cols=line.split(':');let name=cols.next();let found=cols.nth(1).and_then(|s|s.parse::<u32>().ok());
        name==Some("microrunner-ui-evidence")&&found==Some(gid)
    }))
}
pub fn read()->Option<Display>{
    let p=Path::new(ROOT);let dir=fs::symlink_metadata(p).ok()?;
    if !dir.is_dir()||dir.mode()&0o7777!=0o750||!allowed_uid(dir.uid())||!group_uid(dir.gid())||p.canonicalize().ok()?.as_path()!=p{return None}
    let file=OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW|libc::O_NONBLOCK|libc::O_CLOEXEC).open(p.join("display.json")).ok()?;
    let m=file.metadata().ok()?;
    if !m.is_file()||m.nlink()!=1||m.uid()!=dir.uid()||m.gid()!=dir.gid()||m.mode()&0o7777!=0o640||m.len()==0||m.len()>MAX{return None}
    let mut bytes=Vec::new();file.take(MAX+1).read_to_end(&mut bytes).ok()?;
    if bytes.len() as u64!=m.len(){return None}
    let now=SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs();parse(&bytes,now)
}
pub fn merge_worker(snapshot:String,display:Option<Display>)->String{
    let Some(d)=display else{return snapshot};
    let Ok(mut v)=serde_json::from_str::<Value>(&snapshot) else{return snapshot};
    let Some(w)=d.worker else{return snapshot};
    let linked=d.agreements.is_some()||d.lease.as_ref().is_some_and(|l|l.active);
    v["pairing"]=json!({"linked":linked,"worker_id":w,"status":if linked{"Authenticated Worker status verified"}else{"Connection authority not verified"}});
    if let Some(a)=d.agreements{
        let rows=a.rows.iter().map(|r|json!({"id":r.id,"label":r.label,"eligible":r.eligible,"agreed":r.agreed,
            "enabled":r.agreed,"reason":r.reason,"adjustable":false,"state":if r.agreed{"Opted in"}else{"Not opted in"}})).collect::<Vec<_>>();
        v["services"]=json!({"known":true,"revision":a.revision,"rows":rows,"status":"Hosting agreements verified by Kamaji","observed":d.observed});
    }
    if let Some(l)=d.lease{v["enrollment_lease"]=json!(l);}
    if let Some(e)=d.evidence{
        v["authorization_until"]=json!(e.authorization_until);
        if let Some(rows)=e.history{
            v["jobs"]=json!({"native_rows":rows,"history":"","known":true,"status":"Kamaji verified ledger history · last 40 records"});
        }
        if let Some(scopes)=e.podman{
            v["podman_admission"]=json!({"observed":e.observed,"scopes":scopes});
        }
    }
    if let Some(r)=d.release{v["qualification"]=json!({"state":"signed_release_verified","release":r,"observed":d.observed});}
    v.to_string()
}
pub fn merge_runtime(snapshot:String,display:Option<Display>)->String{
    let Some(d)=display else{return snapshot};
    let Ok(mut v)=serde_json::from_str::<Value>(&snapshot) else{return snapshot};
    if let Some(r)=d.release{v["qualification"]=json!("signed_release_verified");v["qualified_release"]=json!(r);}
    if let Some(e)=d.evidence{
        if let Some(scopes)=e.podman{v["podman_admission"]=json!({"observed":e.observed,"scopes":scopes});}
    }
    v.to_string()
}
#[cfg(test)]
mod tests{
    use super::*;
    fn good()->Vec<u8>{serde_json::to_vec(&json!({"schema":1,"worker":"1".repeat(32),"observed":1000,
        "agreements":{"revision":3,"rows":[{"id":"image-reducer","label":"Image Reducer","eligible":true,"agreed":true,"reason":"Qualified"}]},
        "lease":{"active":true,"expires_at":2000,"server_time":1000,"revision":1},
        "release":{"expires_at":1500,"scopes":[{"service":"image-reducer","variant":"still-image-to-png-v1","memory_mib":128,"cpu_milli":1000,"seconds":20}]}})).unwrap()}
    #[test]fn verified_projection_merges_without_dispatch_authority(){
        let d=parse(&good(),1000).unwrap();
        let w:Value=serde_json::from_str(&merge_worker(r#"{"control":{"dispatch_enabled":false}}"#.to_owned(),Some(d.clone()))).unwrap();
        assert_eq!(w["services"]["rows"][0]["agreed"],true);
        assert_eq!(w["enrollment_lease"]["expires_at"],2000);
        assert_eq!(w["control"]["dispatch_enabled"],false);
        let r:Value=serde_json::from_str(&merge_runtime(r#"{"qualification":"not_reported"}"#.to_owned(),Some(d))).unwrap();
        assert_eq!(r["qualification"],"signed_release_verified");
    }
    #[test]fn native_job_history_and_fresh_admission_are_bounded(){
        let mut v:Value=serde_json::from_slice(&good()).unwrap();
        v["evidence"]=json!({"observed":1000,"authorization_until":2000,"history":[{"job_id":"2".repeat(32),"service_id":"image-reducer","runtime":"linux-podman",
            "queued_at":980,"assigned_at":981,"claimed_at":982,"finished_at":986,"outcome":"success","verified":true}],
            "podman":[{"service":"image-reducer","variant":"still-image-to-png-v1","state":"eligible"}]});
        let raw=serde_json::to_vec(&v).unwrap();
        let d=parse(&raw,1000).unwrap();
        let result:Value=serde_json::from_str(&merge_worker("{}".into(),Some(d))).unwrap();
        assert_eq!(result["jobs"]["native_rows"][0]["verified"],true);
        assert_eq!(result["authorization_until"],2000);
        assert_eq!(result["podman_admission"]["scopes"][0]["state"],"eligible");
        assert!(parse(&raw,1041).unwrap().evidence.unwrap().podman.is_none());
        v["evidence"]["history"][0]["verified"]=json!(false);
        assert!(parse(&serde_json::to_vec(&v).unwrap(),1000).is_none());
    }

    #[test]fn expired_future_extra_and_invalid_are_not_displayed(){
        assert!(parse(&good(),1091).is_none());assert!(parse(&good(),999).is_none());
        let mut v:Value=serde_json::from_slice(&good()).unwrap();
        v["credential"]=json!("must not project");assert!(parse(&serde_json::to_vec(&v).unwrap(),1000).is_none());
        v.as_object_mut().unwrap().remove("credential");v["release"]["expires_at"]=json!(999);
        assert!(parse(&serde_json::to_vec(&v).unwrap(),1000).unwrap().release.is_none());
    }
}
