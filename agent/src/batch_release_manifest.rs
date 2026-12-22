//! Review-only v2 batch release-set verifier. The v1 live pilot is unchanged.
//! One independent authorization/qualification pair pins an exact scope set.
//! The approved scope map and public role pins must come from trusted local
//! release policy. Short job leases and runtime readiness remain separate.
use ring::{digest, signature};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;

const AUTH:&[u8]=b"microrunner-worker-batch-release-authorization-v2\0";
const QUAL:&[u8]=b"microrunner-worker-batch-release-qualification-v2\0";
const MAX_WINDOW:u64=7*24*60*60;
const MAX_SCOPES:usize=32;
const MAX_RECORD:usize=24576;
pub(crate) const MAX_ENVELOPE:usize=32768;

#[derive(Clone, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Scope {
    pub service:String, pub variant:String, pub manifest:String, pub release:String, pub image:String,
    pub memory_mib:u32, pub cpu_milli:u32, pub seconds:u32,
}
impl Scope {
    fn key(&self)->(&str,&str,&str){(&self.service,&self.variant,&self.manifest)}
    fn accepted_shape(&self)->bool {
        matches!(self.service.as_str(),"image-reducer"|"word-to-pdf"|"synthetic-render"|"data-analytics")
        && word(&self.service) && word(&self.variant)
        && (self.service!="image-reducer" || self.variant=="still-image-to-png-v1")
        && (self.service!="data-analytics" || self.variant=="closed-collection-summary-v1")
        && hex(&self.manifest,64) && hex(&self.release,64)
        && self.image.strip_prefix("sha256:").is_some_and(|s|hex(s,64))
        && (32..=4096).contains(&self.memory_mib) && (100..=2000).contains(&self.cpu_milli)
        && (1..=55).contains(&self.seconds)
    }
    fn value(&self)->Value {
        // BTreeMap fixes order independently of serde_json preserve_order features.
        json!(BTreeMap::from([
            ("service",json!(self.service)),("variant",json!(self.variant)),("manifest",json!(self.manifest)),
            ("release",json!(self.release)),("image",json!(self.image)),("memory_mib",json!(self.memory_mib)),
            ("cpu_milli",json!(self.cpu_milli)),("seconds",json!(self.seconds))
        ]))
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {record:String,authorization:String,qualification:String}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    schema:u8,environment:String,worker:String,build:String,valid_from:u64,expires_at:u64,scopes:Vec<Scope>,
}
impl Record {
    fn canonical(&self)->String {
        serde_json::to_string(&BTreeMap::from([
            ("schema",json!(self.schema)),("environment",json!(self.environment)),("worker",json!(self.worker)),
            ("build",json!(self.build)),("valid_from",json!(self.valid_from)),("expires_at",json!(self.expires_at)),
            ("scopes",json!(self.scopes.iter().map(Scope::value).collect::<Vec<_>>()))
        ])).expect("fixed record fields are serializable")
    }
}

pub(crate) struct Context<'a> {
    pub worker:&'a str, pub build:&'a str, pub operator:&'a [u8;32], pub qualifier:&'a [u8;32],
    pub worker_public:&'a [u8;32], pub kamaji_public:&'a [u8;32],
    pub approved:&'a [Scope],pub now:u64,
}
#[derive(Debug)]
pub(crate) struct VerifiedRelease {
    pub worker:String,pub build:String,pub valid_from:u64,pub expires_at:u64,pub digest:String,pub scopes:Vec<Scope>,
}
impl VerifiedRelease {
    pub(crate) fn lookup(&self,service:&str,variant:&str,manifest:&str)->Option<&Scope>{
        self.scopes.iter().find(|s|s.key()==(service,variant,manifest))
    }
}

fn word(s:&str)->bool { !s.is_empty() && s.len()<=64 && s.as_bytes()[0].is_ascii_lowercase()
    && s.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-') }
fn hex(s:&str,n:usize)->bool {s.len()==n && s.bytes().all(|b|b.is_ascii_digit()||matches!(b,b'a'..=b'f'))}
fn hex_bytes(bytes:&[u8])->String{bytes.iter().map(|b|format!("{b:02x}")).collect()}
fn sha(raw:&[u8])->String{hex_bytes(digest::digest(&digest::SHA256,raw).as_ref())}
fn decode(s:&str,n:usize)->Result<Vec<u8>,&'static str>{
    if !hex(s,n*2){return Err("wrong signature format")}
    (0..s.len()).step_by(2).map(|i|u8::from_str_radix(&s[i..i+2],16).map_err(|_|"wrong signature format")).collect()
}
pub(crate) fn verify(raw:&[u8],ctx:&Context<'_>)->Result<VerifiedRelease,&'static str>{
    if raw.is_empty()||raw.len()>MAX_ENVELOPE||!hex(ctx.worker,32)||!hex(ctx.build,64)||ctx.now==0{return Err("wrong release context")}
    let keys=[ctx.operator,ctx.qualifier,ctx.worker_public,ctx.kamaji_public];
    for (i,k) in keys.iter().enumerate(){if keys[..i].contains(k){return Err("signer roles not independent")}}
    if &sha(ctx.worker_public)[..32]!=ctx.worker{return Err("worker identity mismatch")}
    let e:Envelope=serde_json::from_slice(raw).map_err(|_|"wrong signed envelope")?;
    let bytes=e.record.as_bytes();
    if bytes.is_empty()||bytes.len()>MAX_RECORD||!e.record.is_ascii(){return Err("wrong signed record length")}
    for (key,domain,sig) in [(ctx.operator,AUTH,e.authorization.as_str()),(ctx.qualifier,QUAL,e.qualification.as_str())] {
        let sig=decode(sig,64)?;
        signature::UnparsedPublicKey::new(&signature::ED25519,key).verify(&[domain,bytes].concat(),&sig)
            .map_err(|_|"signature rejected")?;
    }
    let r:Record=serde_json::from_slice(bytes).map_err(|_|"wrong signed record")?;
    if r.schema!=2||r.environment!="live"||r.worker!=ctx.worker||r.build!=ctx.build||r.canonical()!=e.record
        ||r.valid_from==0||r.valid_from>ctx.now||r.expires_at<=ctx.now||r.expires_at>r.valid_from.saturating_add(MAX_WINDOW)
        ||r.scopes.is_empty()||r.scopes.len()>MAX_SCOPES{return Err("wrong or stale release")}
    for (i,s) in r.scopes.iter().enumerate(){
        if !s.accepted_shape()||i>0&&r.scopes[i-1].key()>=s.key(){return Err("scope set malformed or unordered")}
        let mut allowed=ctx.approved.iter().filter(|a|a.key()==s.key());
        if allowed.next()!=Some(s)||allowed.next().is_some(){return Err("scope not exactly approved")}
    }
    Ok(VerifiedRelease{worker:r.worker,build:r.build,valid_from:r.valid_from,expires_at:r.expires_at,digest:sha(bytes),scopes:r.scopes})
}

#[cfg(test)]
mod tests {
    use super::*;
    #[derive(Deserialize)]
    struct Fixture{envelope:String,worker:String,build:String,operator:String,qualifier:String,
        worker_public:String,kamaji_public:String,allowed:Vec<Scope>,now:u64,digest:String}
    fn fixture()->Fixture{serde_json::from_str(include_str!("batch_release_manifest_fixture.json")).unwrap()}
    fn pin(s:&str)->[u8;32]{decode(s,32).unwrap().try_into().unwrap()}
    #[test]
    fn python_signed_fixture_verifies_in_rust_with_two_exact_scopes(){
        let f=fixture();
        let (op,q,w,k)=(pin(&f.operator),pin(&f.qualifier),pin(&f.worker_public),pin(&f.kamaji_public));
        let ctx=Context{worker:&f.worker,build:&f.build,operator:&op,qualifier:&q,worker_public:&w,kamaji_public:&k,approved:&f.allowed,now:f.now};
        let r=verify(f.envelope.as_bytes(),&ctx).unwrap();
        assert_eq!(r.worker,f.worker);assert_eq!(r.build,f.build);assert_eq!(r.valid_from,1000);assert_eq!(r.expires_at,605800);
        assert_eq!(r.digest,f.digest);assert_eq!(r.scopes,f.allowed);
        let p=&f.allowed[1];assert_eq!(r.lookup(&p.service,&p.variant,&p.manifest),Some(p));
        assert!(r.lookup("data-to-excel","xlsx","missing").is_none());
    }
    #[test]
    fn expiry_revocation_ambiguous_policy_and_signer_alias_fail_closed(){
        let f=fixture();
        let (op,q,w,k)=(pin(&f.operator),pin(&f.qualifier),pin(&f.worker_public),pin(&f.kamaji_public));
        let mut ctx=Context{worker:&f.worker,build:&f.build,operator:&op,qualifier:&q,worker_public:&w,kamaji_public:&k,approved:&f.allowed,now:f.now};
        ctx.now=605800;assert!(verify(f.envelope.as_bytes(),&ctx).is_err());ctx.now=f.now;
        ctx.approved=&f.allowed[..1];assert!(verify(f.envelope.as_bytes(),&ctx).is_err());
        let mut changed=f.allowed.clone();changed[0].memory_mib+=1;ctx.approved=&changed;assert!(verify(f.envelope.as_bytes(),&ctx).is_err());
        let mut duplicate=f.allowed.clone();duplicate.push(f.allowed[0].clone());ctx.approved=&duplicate;assert!(verify(f.envelope.as_bytes(),&ctx).is_err());
        ctx.approved=&f.allowed;ctx.qualifier=&op;assert!(verify(f.envelope.as_bytes(),&ctx).is_err());
    }
    #[test]
    fn tamper_and_unknown_envelope_fields_fail_closed(){
        let f=fixture();
        let (op,q,w,k)=(pin(&f.operator),pin(&f.qualifier),pin(&f.worker_public),pin(&f.kamaji_public));
        let ctx=Context{worker:&f.worker,build:&f.build,operator:&op,qualifier:&q,worker_public:&w,kamaji_public:&k,approved:&f.allowed,now:f.now};
        let mut e:Value=serde_json::from_str(&f.envelope).unwrap();
        e["authorization"]=json!("0".repeat(128));assert!(verify(e.to_string().as_bytes(),&ctx).is_err());
        let mut e:Value=serde_json::from_str(&f.envelope).unwrap();e["operator"]=json!(f.operator);
        assert!(verify(e.to_string().as_bytes(),&ctx).is_err());
    }
}
