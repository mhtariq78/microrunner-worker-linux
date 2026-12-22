//! Kamaji's published version envelope, independently checked by the Debian Worker.
//! This module does not grant dispatch, store credentials, or make network calls.
use ring::{digest,signature};
use serde::Deserialize;
use serde_json::{json,Value};
use std::collections::{BTreeMap,HashMap};

const DOMAIN: &[u8]=b"microrunner:service-release-sync:v1\0";
const TTL:u64=7*24*3600;
const MAX:u64=i64::MAX as u64;

#[derive(Clone,Debug,Eq,PartialEq,Deserialize)]
#[serde(deny_unknown_fields)]
struct PublishedRecipeEnvelope {
    service:String, env:String, generation:u64, platform:String, runtime:String, version:String,
    artifact_sha256:String, expires:u64,
}
#[derive(Clone,Debug)]
pub(crate) struct VerifiedRecipeRelease { body:PublishedRecipeEnvelope, release:String }
#[derive(Debug,Eq,PartialEq)]
pub(crate) struct QueuedPin(String);
#[derive(Debug,PartialEq,Eq)]
pub(crate) enum Block { Envelope, Scope, Freshness, Rollback, Artifact, Qualification, NotActive }
fn sha(data:&[u8])->String {
    digest::digest(&digest::SHA256,data).as_ref().iter().map(|b|format!("{b:02x}")).collect()
}
fn hex(value:&str)->bool {
    value.len()==64&&value.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))
}
fn label(v:&str,version:bool)->bool {
    let alpha=|b:u8|b.is_ascii_lowercase()||b.is_ascii_digit()||(version&&b.is_ascii_uppercase());
    !v.is_empty()&&v.len()<=64&&alpha(v.as_bytes()[0])
        &&v.bytes().all(|b|alpha(b)||b".-_".contains(&b)||(version&&b==b'+'))
}
fn canonical(w:&PublishedRecipeEnvelope)->Vec<u8> {
    let f:BTreeMap<&str,Value>=BTreeMap::from([
        ("service",json!(w.service)),("env",json!(w.env)),("generation",json!(w.generation)),
        ("platform",json!(w.platform)),("runtime",json!(w.runtime)),("version",json!(w.version)),
        ("artifact_sha256",json!(w.artifact_sha256)),("expires",json!(w.expires)),
    ]);
    serde_json::to_vec(&f).expect("JSON scalars")
}
pub(crate) fn verify_published_recipe(raw:&[u8],sig:&[u8],pin:&[u8;32],now:u64,scope:(&str,&str,&str,&str))->Result<VerifiedRecipeRelease,Block>{
    if raw.is_empty()||raw.len()>4096||sig.len()!=64 {return Err(Block::Envelope)}
    signature::UnparsedPublicKey::new(&signature::ED25519,pin)
        .verify(&[DOMAIN,raw].concat(),sig).map_err(|_|Block::Envelope)?;
    let body:PublishedRecipeEnvelope=serde_json::from_slice(raw).map_err(|_|Block::Envelope)?;
    if !label(&body.service,false)||!label(&body.platform,false)||!label(&body.runtime,false)
        ||!label(&body.version,true)||!hex(&body.artifact_sha256)||!matches!(body.env.as_str(),"test"|"stage"|"live")
        ||body.generation==0||body.generation>MAX||canonical(&body)!=raw {return Err(Block::Envelope)}
    if (&*body.service,&*body.platform,&*body.runtime,&*body.env)!=scope{return Err(Block::Scope)}
    if body.expires<=now||body.expires>now.saturating_add(TTL){return Err(Block::Freshness)}
    Ok(VerifiedRecipeRelease{body,release:sha(raw)})
}

// A single service lane. Persistence and release retrieval are owned by the caller.
#[derive(Default)]
pub(crate) struct RecipeReleaseCache {
    desired:Option<VerifiedRecipeRelease>,
    active:Option<String>,
    retained:HashMap<String,VerifiedRecipeRelease>,
}
impl RecipeReleaseCache {
    pub(crate) fn stage(&mut self, candidate:VerifiedRecipeRelease, artifact:&[u8],now:u64)->Result<&str,Block>{
        if candidate.body.expires<=now{return Err(Block::Freshness)}
        if let Some(old)=&self.desired{
            if (&old.body.service,&old.body.platform,&old.body.runtime,&old.body.env)
                !=(&candidate.body.service,&candidate.body.platform,&candidate.body.runtime,&candidate.body.env){return Err(Block::Scope)}
            if old.body.generation>candidate.body.generation||
                (old.body.generation==candidate.body.generation&&old.release!=candidate.release){return Err(Block::Rollback)}
        }
        if sha(artifact)!=candidate.body.artifact_sha256{return Err(Block::Artifact)}
        let id=candidate.release.clone();
        self.retained.insert(id,candidate.clone());
        self.desired=Some(candidate);
        Ok(&self.desired.as_ref().expect("staged").release)
    }
    pub(crate) fn qualification_report(&self, release:&str,suite_digest:&str,evidence_digest:&str,now:u64)->Result<Value,Block>{
        let r=self.desired.as_ref().filter(|r|r.release==release).ok_or(Block::Qualification)?;
        if r.body.expires<=now{return Err(Block::Freshness)}
        if !hex(suite_digest)||!hex(evidence_digest){return Err(Block::Qualification)}
        // This describes a result to verify. Neither a heartbeat nor this report implies an agreement.
        Ok(json!({"service":r.body.service,"platform":r.body.platform,"runtime":r.body.runtime,"environment":r.body.env,
            "release_sha256":r.release,"version":r.body.version,"fixture_suite_sha256":suite_digest,
            "evidence_sha256":evidence_digest}))
    }
    // Intentionally no public activation API. A signed Kamaji qualification receipt must
    // be wired and validated before a caller may activate a release.
    pub(crate) fn pin_active(&self,now:u64)->Result<QueuedPin,Block>{
        let id=self.active.as_ref().ok_or(Block::NotActive)?;
        let r=self.retained.get(id).ok_or(Block::NotActive)?;
        if r.body.expires<=now{return Err(Block::Freshness)}
        Ok(QueuedPin(id.clone()))
    }
    pub(crate) fn exact_artifact(&self, queued_pin:&QueuedPin)->Result<(&str,&str),Block>{
        let r=self.retained.get(&queued_pin.0).ok_or(Block::NotActive)?;
        Ok((&r.body.version,&r.body.artifact_sha256))
    }
}
#[cfg(test)]
mod tests{
    use super::*;
    use ring::{rand::SystemRandom,signature::{Ed25519KeyPair,KeyPair}};
    const SCOPE:(&str,&str,&str,&str)=("image-reducer","linux-amd64","linux-podman","stage");
    fn sign(key:&Ed25519KeyPair,g:u64,artifact:&[u8])->(Vec<u8>,Vec<u8>){
        let ran=canonical(&PublishedRecipeEnvelope{service:SCOPE.0.into(),platform:SCOPE.1.into(),runtime:SCOPE.2.into(),env:SCOPE.3.into(),
            generation:g,version:format!("v{g}"),artifact_sha256:sha(artifact),expires:120});
        let sig=key.sign(&[DOMAIN,&ran].concat()); (ran,sig.as_ref().to_vec())
    }
    fn key()->Ed25519KeyPair{
        Ed25519KeyPair::from_pkcs8(Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap().as_ref()).unwrap()
    }
    #[test]fn exact_versions_remain_available_without_automatic_activation(){
        let k=key(); let mut c=RecipeReleaseCache::default();
        let publish=|g,a|{let (raw,sig)=sign(&k,g,a);verify_published_recipe(&raw,&sig,k.public_key().as_ref().try_into().unwrap(),100,SCOPE).unwrap()};
        let first=c.stage(publish(1,b"old"),b"old",100).unwrap().to_owned();
        assert_eq!(c.pin_active(100),Err(Block::NotActive));
        c.active=Some(first.clone()); // Test stand-in for previously activated exact release.
        let second=c.stage(publish(2,b"new"),b"new",100).unwrap().to_owned();
        assert_ne!(first,second);
        let pinned=c.pin_active(100).unwrap();
        assert_eq!(pinned,QueuedPin(first.clone()));
        assert_eq!(c.exact_artifact(&pinned).unwrap().0,"v1");
        assert_eq!(c.desired.as_ref().unwrap().body.version,"v2");
        assert_eq!(c.stage(publish(1,b"old"),b"old",100),Err(Block::Rollback));
        assert_eq!(c.stage(publish(2,b"replacement"),b"replacement",100),Err(Block::Rollback));
    }
    #[test]fn refuses_wrong_artifact_environment_expiry_and_tampering(){
        let k=key(); let (raw,sig)=sign(&k,1,b"document");let pin=k.public_key().as_ref().try_into().unwrap();
        assert_eq!(verify_published_recipe(&raw,&sig,pin,120,SCOPE).unwrap_err(),Block::Freshness);
        assert_eq!(verify_published_recipe(&raw,&sig,pin,100,(SCOPE.0,SCOPE.1,SCOPE.2,"live")).unwrap_err(),Block::Scope);
        let mut tampered=raw.clone();tampered.push(b' ');
        assert_eq!(verify_published_recipe(&tampered,&sig,pin,100,SCOPE).unwrap_err(),Block::Envelope);
        let mut c=RecipeReleaseCache::default();
        assert_eq!(c.stage(verify_published_recipe(&raw,&sig,pin,100,SCOPE).unwrap(),b"other",100),Err(Block::Artifact));
        let current=c.stage(verify_published_recipe(&raw,&sig,pin,100,SCOPE).unwrap(),b"document",100).unwrap().to_owned();
        assert_eq!(c.qualification_report(&current,&sha(b"Windows parity suite"),"invalid",100),Err(Block::Qualification));
        let report=c.qualification_report(&current,&sha(b"Windows parity suite"),&sha(b"local fixture evidence"),100).unwrap();
        assert_eq!(report["version"],"v1");
        assert_eq!(report["runtime"],"linux-podman");
        assert!(report.get("agreement").is_none());
    }
    #[test]fn accepts_exact_kamaji_publisher_wire(){
        use base64::{Engine as _,engine::general_purpose::STANDARD};
        // Signed by the canonical Kamaji review publisher with a disposable fixture key.
        let raw=STANDARD.decode("eyJhcnRpZmFjdF9zaGEyNTYiOiIzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzMzIiwiZW52Ijoic3RhZ2UiLCJleHBpcmVzIjoyMDAwLCJnZW5lcmF0aW9uIjozMSwicGxhdGZvcm0iOiJsaW51eC1hbWQ2NCIsInJ1bnRpbWUiOiJsaW51eC1wb2RtYW4iLCJzZXJ2aWNlIjoiaW1hZ2UtcmVkdWNlciIsInZlcnNpb24iOiIyMDI2LjEyK2ZpeHR1cmUxIn0=").unwrap();
        let key=STANDARD.decode("VxXV6803ooTLn9VBdk1C1ntGjCB0Y7VadiQYD+L9NbA=").unwrap();
        let sig=STANDARD.decode("HxydfFzksd/7oEAB4vVjQV3y12AYptsWx5Qoz0d46IPC946CukJqBOw/v+FNrlqLaiPK2cpPnX9Z70mmzEsPBw==").unwrap();
        let version=verify_published_recipe(&raw,&sig,key.as_slice().try_into().unwrap(),1000,SCOPE).unwrap();
        assert_eq!(version.release,"aa051d7121fdbd9b9e4f5ec0fcd6296e5c5be342c9cab3c016b194f11e998888");
        assert_eq!(version.body.version,"2026.12+fixture1");
    }

}
