//! Service-neutral Kamaji batch handoff. Wiring the production launch policy is
//! separate: this layer cannot mint qualification, authorize an image, or open a session.
use crate::{
    offline_reservation::reserve_released,
    podman_claim::{self, Context, Scope, Verified},
    runtime_admission::{decide, AdmissionMode, Decision, Inputs},
};
use base64::{engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD}, Engine};
use reqwest::blocking::{Client, RequestBuilder};
use ring::{digest, rand::{SecureRandom,SystemRandom},signature::{Ed25519KeyPair,KeyPair}};
use serde::Deserialize;
use serde_json::json;
use std::{io::Read,path::Path,time::Duration};

const CLAIM: &str = "/worker/v1/podman-customer/claim";
const COMPLETE: &str = "/worker/v1/podman-customer/complete";
const READY_DOMAIN: &[u8] = b"microrunner-podman-customer-readiness-v1\0";
const READY_DOMAIN_V2: &[u8] = b"microrunner-podman-customer-readiness-v2\0";
const OUTPUT_DOMAIN: &[u8] = b"microrunner-podman-customer-output-v1\0";
const CLAIM_LIMIT: usize = 5_340_000;
const OUTPUT_LIMIT: usize = 4_000_000;

#[derive(Debug,Eq,PartialEq)]
pub(crate) enum Outcome { Idle, Accepted, NoEligibleServices, AdmissionLost, DuplicateOrNoCustody, BadClaim, RenderFailed, CompletionUnconfirmed, Transport }

pub(crate) type HandoffResult<T> = Result<T, Outcome>;

fn hex(b:&[u8])->String { b.iter().map(|v|format!("{v:02x}")).collect() }
fn sha(b:&[u8])->String { hex(digest::digest(&digest::SHA256,b).as_ref()) }
fn lower_hex(s:&str,n:usize)->bool { s.len()==n && s.bytes().all(|v|v.is_ascii_digit()||(b'a'..=b'f').contains(&v)) }

fn poll_envelope(key:&Ed25519KeyPair,worker:&str,build:&str,issued:u64,nonce:&str,grant:Option<&str>)->HandoffResult<Vec<u8>> {
    if !lower_hex(worker,32)||!lower_hex(build,64)||!lower_hex(nonce,32)
        || nonce.bytes().all(|c|c==b'0') || issued==0 || &sha(key.public_key().as_ref())[..32]!=worker {
        return Err(Outcome::AdmissionLost);
    }
    let facts=match grant {
        Some(g) if lower_hex(g,64)=>json!([worker,build,issued,nonce,g]),
        Some(_)=>return Err(Outcome::AdmissionLost),
        None=>json!([worker,build,issued,nonce]),
    }.to_string();
    let signature=hex(key.sign(&[READY_DOMAIN,facts.as_bytes()].concat()).as_ref());
    Ok(json!({"schema":1,"build_sha256":build,
        "readiness":URL_SAFE_NO_PAD.encode(json!([issued,nonce,signature]).to_string())}).to_string().into_bytes())
}

fn poll_envelope_v2(key:&Ed25519KeyPair,worker:&str,build:&str,issued:u64,nonce:&str,grant:&str,active:u32)->HandoffResult<Vec<u8>>{
    if !lower_hex(worker,32)||!lower_hex(build,64)||!lower_hex(nonce,32)||!lower_hex(grant,64)
        ||nonce.bytes().all(|c|c==b'0')||issued==0||&sha(key.public_key().as_ref())[..32]!=worker{
        return Err(Outcome::AdmissionLost)
    }
    let mask=format!("{active:08x}");
    let facts=json!([worker,build,issued,nonce,grant,mask]).to_string();
    let signature=hex(key.sign(&[READY_DOMAIN_V2,facts.as_bytes()].concat()).as_ref());
    Ok(json!({"schema":2,"build_sha256":build,
        "readiness":URL_SAFE_NO_PAD.encode(json!([issued,nonce,mask,signature]).to_string())}).to_string().into_bytes())
}

fn output_proof(key:&Ed25519KeyPair,c:&Verified,output:&[u8])->String {
    let facts=json!([c.worker,c.job_id,c.lease,c.service,c.variant,c.manifest_sha256,c.release_sha256,
                     sha(&c.input),sha(output),c.lease_until]).to_string();
    STANDARD.encode(key.sign(&[OUTPUT_DOMAIN,facts.as_bytes()].concat()).as_ref())
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Receipt { state:String,output_sha256:String }

fn receipt_matches(reply:&[u8],output:&[u8])->bool {
    serde_json::from_slice::<Receipt>(reply).is_ok_and(|r|r.state=="accepted"&&r.output_sha256==sha(output))
}

/// Admission sources must independently validate live control, agreement,
/// service authorization, release/recipe, resources and rootless delegation.
/// A route-backed service needs separate lifecycle handling and is not a Batch.
pub(crate) trait BatchAdmission {
    fn evidence(&self, service:&Scope<'_>, at:u64) -> Option<Inputs<'_>>;
}

impl BatchRenderer for crate::rootless_batch_renderer::RootlessArtifactEngine<'_> {
    fn render(&mut self, claim:&Verified)->HandoffResult<Vec<u8>> {
        let job=crate::artifact_podman::ArtifactRequest{
            service:&claim.service,variant:&claim.variant,manifest_sha256:&claim.manifest_sha256,
            release_sha256:&claim.release_sha256,deadline:claim.lease_until,input:&claim.input,
        };
        self.execute_job(&job).map_err(|_|Outcome::RenderFailed)
    }
}

pub(crate) trait BatchRenderer {
    /// Only execute a locally approved recipe for this exact signed claim.
    /// Implementations must apply an output bound and kill execution by the lease deadline.
    fn render(&mut self, claim:&Verified) -> HandoffResult<Vec<u8>>;
}

/// The exchange contract is fixed to Kamaji's existing HTTPS claim and
/// completion endpoints. An error on completion is ambiguous; never resend.
pub(crate) trait Exchange {
    fn claim(&self, request:Vec<u8>)->HandoffResult<Vec<u8>>;
    fn complete(&self, claim:&Verified,proof:&str,output:&[u8])->HandoffResult<Vec<u8>>;
}

pub(crate) struct HttpsExchange {
    base:reqwest::Url, http:Client, bearer:zeroize::Zeroizing<String>,
}

impl HttpsExchange {
    pub(crate) fn new(origin:&str, bearer:zeroize::Zeroizing<String>)->HandoffResult<Self> {
        let base=reqwest::Url::parse(origin).map_err(|_|Outcome::Transport)?;
        if base.scheme()!="https" || !base.username().is_empty() || base.password().is_some()
            || base.host_str().is_none() || base.path()!="/" || base.query().is_some() || base.fragment().is_some()
            || bearer.len()!=43 || !bearer.bytes().all(|b|b.is_ascii_alphanumeric()||b==b'_'||b==b'-') {
            return Err(Outcome::Transport);
        }
        let http=Client::builder().https_only(true).no_proxy().redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_secs(3)).timeout(Duration::from_secs(5))
            .build().map_err(|_|Outcome::Transport)?;
        Ok(Self{base,http,bearer})
    }
    fn post(&self, path:&str)->HandoffResult<RequestBuilder> {
        let uri=self.base.join(path).map_err(|_|Outcome::Transport)?;
        Ok(self.http.post(uri).bearer_auth(self.bearer.as_str()).header("Accept","application/json"))
    }
    fn response(request:RequestBuilder, limit:usize)->HandoffResult<Vec<u8>> {
        let response=request.send().map_err(|_|Outcome::Transport)?;
        if response.status()!=200 || response.headers().get("Content-Type").and_then(|v|v.to_str().ok())
            .and_then(|v|v.split(';').next())!=Some("application/json") {
            return Err(Outcome::Transport);
        }
        let mut out=Vec::new();
        response.take(limit as u64+1).read_to_end(&mut out).map_err(|_|Outcome::Transport)?;
        if out.len()>limit {return Err(Outcome::Transport)}
        Ok(out)
    }
}

impl Exchange for HttpsExchange {
    fn claim(&self,request:Vec<u8>)->HandoffResult<Vec<u8>> {
        Self::response(self.post(CLAIM)?.header("Content-Type","application/json").body(request),CLAIM_LIMIT)
    }
    fn complete(&self, claim:&Verified,proof:&str,output:&[u8])->HandoffResult<Vec<u8>> {
        Self::response(self.post(COMPLETE)?.header("Content-Type","application/octet-stream")
            .header("X-MR-Job-Id",&claim.job_id).header("X-MR-Podman-Lease",&claim.lease)
            .header("X-MR-Podman-Proof",proof).body(output.to_vec()),4096)
    }
}

pub(crate) struct WorkerBatch<'a> {
    pub worker:&'a str, pub build:&'a str, pub key:&'a Ed25519KeyPair, pub kamaji_key:&'a [u8;32],
    pub release_set:bool, pub grant_binding:Option<&'a str>, pub reservation_dir:&'a Path, pub scopes:&'a [Scope<'a>],
}

fn is_allowed(i:&Inputs<'_>, worker:&str, build:&str, scope:&Scope<'_>, at:u64)->bool {
    i.now==at && i.mode==AdmissionMode::Released && i.expected.worker==worker && i.expected.build==build
        && i.expected.service==scope.service && i.expected.variant==scope.variant
        && i.expected.runtime_manifest==scope.manifest_sha256 && i.expected.release==scope.release_sha256
}

pub(crate) fn serve_once(w:&WorkerBatch<'_>, admission:&impl BatchAdmission, server:&impl Exchange,
                         renderer:&mut impl BatchRenderer, clock:impl Fn()->HandoffResult<u64>)->HandoffResult<Outcome> {
    if w.key.public_key().as_ref()==w.kamaji_key {return Err(Outcome::AdmissionLost)}
    let at=clock()?;
    if w.release_set && (w.scopes.is_empty()||w.scopes.len()>32||w.grant_binding.is_none()){
        return Err(Outcome::AdmissionLost)
    }
    let mut active=Vec::new();
    let mut mask=0u32;
    for (index,s) in w.scopes.iter().enumerate() {
        if let Some(i)=admission.evidence(s,at) {
            if is_allowed(&i,w.worker,w.build,s,at) && decide(i)==Decision::AllowReleased {
                active.push(Scope{service:s.service,variant:s.variant,manifest_sha256:s.manifest_sha256,release_sha256:s.release_sha256});
                if w.release_set {mask|=1u32<<index;}
            }
        }
    }
    if active.is_empty()&&!w.release_set{return Ok(Outcome::NoEligibleServices)}
    if active.len()>64 {return Err(Outcome::AdmissionLost)}
    let mut seed=[0u8;16];
    SystemRandom::new().fill(&mut seed).map_err(|_|Outcome::Transport)?;
    let nonce=hex(&seed);
    let envelope=if w.release_set{
        poll_envelope_v2(w.key,w.worker,w.build,at,&nonce,w.grant_binding.ok_or(Outcome::AdmissionLost)?,mask)?
    }else{poll_envelope(w.key,w.worker,w.build,at,&nonce,w.grant_binding)?};
    let raw=server.claim(envelope)?;
    let after=clock()?;
    if active.is_empty(){
        // A V2 zero-mask poll actively withdraws every service. Only an
        // explicitly empty, closed response is valid in this state.
        #[derive(Deserialize)] #[serde(deny_unknown_fields)]
        struct EmptyReply {schema:u8,job:serde_json::Value}
        let r:EmptyReply=serde_json::from_slice(&raw).map_err(|_|Outcome::BadClaim)?;
        return if r.schema==1 && r.job.is_null(){Ok(Outcome::NoEligibleServices)}else{Err(Outcome::BadClaim)}
    }
    let ctx=Context{worker:w.worker,build:w.build,nonce:&nonce,current_unix_seconds:after,
        kamaji_public_key:w.kamaji_key,scopes:&active};
    let Some(claim)=podman_claim::verify(&raw,&ctx).map_err(|_|Outcome::BadClaim)? else {return Ok(if active.is_empty(){Outcome::NoEligibleServices}else{Outcome::Idle})};
    let s=Scope{service:&claim.service,variant:&claim.variant,manifest_sha256:&claim.manifest_sha256,release_sha256:&claim.release_sha256};
    let i=admission.evidence(&s,after).ok_or(Outcome::AdmissionLost)?;
    if !is_allowed(&i,w.worker,w.build,&s,after) {return Err(Outcome::AdmissionLost)}
    reserve_released(w.reservation_dir,&claim,i).map_err(|_|Outcome::DuplicateOrNoCustody)?;
    let output=renderer.render(&claim).map_err(|_|Outcome::RenderFailed)?;
    if output.is_empty() || output.len()>OUTPUT_LIMIT || clock()? >= claim.lease_until {
        return Err(Outcome::RenderFailed);
    }
    let proof=output_proof(w.key,&claim,&output);
    let reply=server.complete(&claim,&proof,&output).map_err(|_|Outcome::CompletionUnconfirmed)?;
    if !receipt_matches(&reply,&output){return Err(Outcome::CompletionUnconfirmed)}
    Ok(Outcome::Accepted)
}


/// Repeatedly reconsider live admission while using the existing durable
/// reservation for unknown outcomes. Reports only bounded status enums; real
/// startup wiring must supply the local trust, health, and qualification providers.
pub(crate) fn supervise(w:&WorkerBatch<'_>, admission:&impl BatchAdmission, server:&impl Exchange,
                         renderer:&mut impl BatchRenderer, clock:impl Fn()->HandoffResult<u64>,
                         stopped:impl Fn()->bool, mut report:impl FnMut(&HandoffResult<Outcome>)) {
    let mut failures=0_u32;
    while !stopped() {
        let outcome=serve_once(w,admission,server,renderer,&clock);
        report(&outcome);
        failures=if outcome.is_err(){failures.saturating_add(1).min(5)}else{0};
        let delay=match outcome {
            Ok(Outcome::Accepted)=>1,
            Ok(Outcome::NoEligibleServices)=>5,
            Ok(_)=>2,
            Err(_)=>1_u64<<failures,
        };
        let until=std::time::Instant::now()+Duration::from_secs(delay);
        while !stopped() && std::time::Instant::now()<until {
            std::thread::sleep(Duration::from_millis(100));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::signature::{UnparsedPublicKey,ED25519};
    #[test]
    fn signs_canonical_kamaji_readiness_and_refuses_wrong_worker() {
        let k=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let k=Ed25519KeyPair::from_pkcs8(k.as_ref()).unwrap();
        let who=&sha(k.public_key().as_ref())[..32];
        let build="a".repeat(64);let nonce="b".repeat(32);
        let p=poll_envelope(&k,who,&build,101,&nonce,None).unwrap();
        let v:serde_json::Value=serde_json::from_slice(&p).unwrap();
        let r=URL_SAFE_NO_PAD.decode(v["readiness"].as_str().unwrap()).unwrap();
        let r:serde_json::Value=serde_json::from_slice(&r).unwrap();
        let sig=r[2].as_str().unwrap();
        let sig=(0..128).step_by(2).map(|i|u8::from_str_radix(&sig[i..i+2],16).unwrap()).collect::<Vec<_>>();
        let bytes=[READY_DOMAIN,json!([who,build,101,nonce]).to_string().as_bytes()].concat();
        UnparsedPublicKey::new(&ED25519,k.public_key().as_ref()).verify(&bytes,&sig).unwrap();
        assert_eq!(poll_envelope(&k,&"c".repeat(32),&build,101,&nonce,None),Err(Outcome::AdmissionLost));
    }
    #[test]
    fn v2_scope_mask_is_canonical_and_cryptographically_bound(){
        let k=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let k=Ed25519KeyPair::from_pkcs8(k.as_ref()).unwrap();
        let who=&sha(k.public_key().as_ref())[..32];
        let build="a".repeat(64);let nonce="b".repeat(32);let grant="c".repeat(64);
        for (mask,expected) in [(0,"00000000"),(2,"00000002"),(u32::MAX,"ffffffff")]{
            let p=poll_envelope_v2(&k,who,&build,101,&nonce,&grant,mask).unwrap();
            let v:serde_json::Value=serde_json::from_slice(&p).unwrap();
            assert_eq!(v["schema"],2);
            let r=URL_SAFE_NO_PAD.decode(v["readiness"].as_str().unwrap()).unwrap();
            let r:serde_json::Value=serde_json::from_slice(&r).unwrap();
            assert_eq!(r[2],expected);
            let sig=r[3].as_str().unwrap();
            let sig=(0..128).step_by(2).map(|i|u8::from_str_radix(&sig[i..i+2],16).unwrap()).collect::<Vec<_>>();
            let bytes=[READY_DOMAIN_V2,json!([who,build,101,nonce,grant,expected]).to_string().as_bytes()].concat();
            UnparsedPublicKey::new(&ED25519,k.public_key().as_ref()).verify(&bytes,&sig).unwrap();
            let altered=[READY_DOMAIN_V2,json!([who,build,101,nonce,grant,"00000001"]).to_string().as_bytes()].concat();
            assert!(UnparsedPublicKey::new(&ED25519,k.public_key().as_ref()).verify(&altered,&sig).is_err());
        }
    }
    #[test]
    fn zero_mask_still_polls_but_never_accepts_a_job(){
        use std::cell::Cell;
        struct NoneReady;
        impl BatchAdmission for NoneReady{
            fn evidence(&self,_:&Scope<'_>,_:u64)->Option<Inputs<'_>>{None}
        }
        struct NoRender;
        impl BatchRenderer for NoRender{
            fn render(&mut self,_:&Verified)->HandoffResult<Vec<u8>>{panic!("zero scope must not render")}
        }
        struct Peer{polls:Cell<u32>,invalid:bool}
        impl Exchange for Peer{
            fn claim(&self,raw:Vec<u8>)->HandoffResult<Vec<u8>>{
                let p:serde_json::Value=serde_json::from_slice(&raw).unwrap();
                assert_eq!(p["schema"],2);
                let r:serde_json::Value=serde_json::from_slice(&URL_SAFE_NO_PAD.decode(p["readiness"].as_str().unwrap()).unwrap()).unwrap();
                assert_eq!(r[2],"00000000");
                self.polls.set(self.polls.get()+1);
                Ok(if self.invalid{b"{\"schema\":1,\"job\":{}}".to_vec()}else{b"{\"schema\":1,\"job\":null}".to_vec()})
            }
            fn complete(&self,_:&Verified,_:&str,_:&[u8])->HandoffResult<Vec<u8>>{panic!("zero scope cannot complete")}
        }
        let key=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let key=Ed25519KeyPair::from_pkcs8(key.as_ref()).unwrap();
        let server=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let server=Ed25519KeyPair::from_pkcs8(server.as_ref()).unwrap();
        let worker=&sha(key.public_key().as_ref())[..32];let build="a".repeat(64);let grant="b".repeat(64);let manifest="c".repeat(64);let release="d".repeat(64);
        let scopes=[Scope{service:"image-reducer",variant:"png",manifest_sha256:&manifest,release_sha256:&release}];
        let w=WorkerBatch{worker,release_set:true,grant_binding:Some(&grant),build:&build,key:&key,kamaji_key:server.public_key().as_ref().try_into().unwrap(),reservation_dir:Path::new("/unused"),scopes:&scopes};
        let peer=Peer{polls:Cell::new(0),invalid:false};
        assert_eq!(serve_once(&w,&NoneReady,&peer,&mut NoRender,||Ok(101)),Ok(Outcome::NoEligibleServices));
        assert_eq!(peer.polls.get(),1);
        let bad=Peer{polls:Cell::new(0),invalid:true};
        assert_eq!(serve_once(&w,&NoneReady,&bad,&mut NoRender,||Ok(101)),Err(Outcome::BadClaim));
    }
    #[test]
    fn exact_hash_and_closed_receipt_are_required() {
        let result=b"png";
        let v=json!({"state":"accepted","output_sha256":sha(result)});
        assert!(receipt_matches(v.to_string().as_bytes(),result));
        assert!(!receipt_matches(v.to_string().as_bytes(),b"other"));
        assert!(!receipt_matches(json!({"state":"accepted","output_sha256":sha(result),"extra":true}).to_string().as_bytes(),result));
    }
    #[test]
    fn one_released_scope_does_not_require_the_rest_and_executes_once() {
        use crate::runtime_admission::{Lane,Evidence};
        use std::{cell::Cell,os::unix::fs::DirBuilderExt};
        if unsafe{libc::geteuid()}==0{return}
        let signing=||{
            let seed=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
            Ed25519KeyPair::from_pkcs8(seed.as_ref()).unwrap()
        };
        let worker_key=signing();
        let controller=signing();
        let worker=&sha(worker_key.public_key().as_ref())[..32];
        let build="5".repeat(64);
        let manifest="a".repeat(64);
        let release="b".repeat(64);
        let lane=Lane{service:"word-to-pdf",variant:"docx-to-pdf",worker,build:&build,
            runtime_manifest:&manifest,release:&release};
        struct Admission<'a>{ lane:Lane<'a>, calls:Cell<u32> }
        impl BatchAdmission for Admission<'_>{
            fn evidence(&self,s:&Scope<'_>, at:u64)->Option<Inputs<'_>>{
                if s.service!=self.lane.service {return None}
                self.calls.set(self.calls.get()+1);
                let e=Evidence{lane:self.lane,valid_from:90,expires_at:128,mode:AdmissionMode::Released};
                Some(Inputs{mode:AdmissionMode::Released,operator_opt_in:true,capacity_ok:true,
                    consecutive_checkins:2,control_fresh:true,rootless_delegated:true,expected:self.lane,
                    qualification:Some(e),authorization:Some(e),now:at})
            }
        }
        struct LocalPeer<'a>{ lane:Lane<'a>, key:&'a Ed25519KeyPair, completes:Cell<u32> }
        impl Exchange for LocalPeer<'_>{
            fn claim(&self,raw:Vec<u8>)->HandoffResult<Vec<u8>>{
                let request:serde_json::Value=serde_json::from_slice(&raw).unwrap();
                let ready=URL_SAFE_NO_PAD.decode(request["readiness"].as_str().unwrap()).unwrap();
                let ready:serde_json::Value=serde_json::from_slice(&ready).unwrap();
                let nonce=ready[1].as_str().unwrap();
                let k=self.lane;
                let job="c".repeat(32); let lease="d".repeat(64); let data=b"test document";
                let facts=json!([k.worker,k.build,job,lease,k.service,k.variant,k.runtime_manifest,k.release,sha(data),125,nonce])
                    .to_string();
                let sig=hex(self.key.sign(&[b"microrunner-podman-customer-claim-v1\0",facts.as_bytes()].concat()).as_ref());
                Ok(json!({"schema":1,"job":{"job_id":job,"lease":lease,"lease_until":125,
                    "service":k.service,"variant":k.variant,"manifest_sha256":k.runtime_manifest,
                    "release_sha256":k.release,"runtime":"linux-podman","input_b64":STANDARD.encode(data),"signature":sig}})
                    .to_string().into_bytes())
            }
            fn complete(&self,claim:&Verified,proof:&str,output:&[u8])->HandoffResult<Vec<u8>>{
                assert_eq!(claim.service,"word-to-pdf");
                assert_eq!(STANDARD.decode(proof).unwrap().len(),64);
                self.completes.set(self.completes.get()+1);
                Ok(json!({"state":"accepted","output_sha256":sha(output)}).to_string().into_bytes())
            }
        }
        struct Renderer(u32);
        impl BatchRenderer for Renderer {
            fn render(&mut self, claim:&Verified)->HandoffResult<Vec<u8>>{
                self.0+=1;assert_eq!(claim.input,b"test document");Ok(b"verified-output".to_vec())
            }
        }
        let mut seed=[0u8;8];SystemRandom::new().fill(&mut seed).unwrap();
        let dir=std::env::temp_dir().join(format!("mr-batch-{}",hex(&seed)));
        std::fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let scopes=[Scope{service:"image-reducer",variant:"png",manifest_sha256:&manifest,release_sha256:&release},
            Scope{service:lane.service,variant:lane.variant,manifest_sha256:&manifest,release_sha256:&release}];
        let w=WorkerBatch{worker,release_set:false,grant_binding:None,build:&build,key:&worker_key,kamaji_key:controller.public_key().as_ref().try_into().unwrap(),
            reservation_dir:&dir,scopes:&scopes};
        let peer=LocalPeer{lane,key:&controller,completes:Cell::new(0)};
        let a=Admission{lane,calls:Cell::new(0)};
        let mut r=Renderer(0);
        assert_eq!(serve_once(&w,&a,&peer,&mut r,||Ok(100)),Ok(Outcome::Accepted));
        assert_eq!(serve_once(&w,&a,&peer,&mut r,||Ok(100)),Err(Outcome::DuplicateOrNoCustody));
        assert_eq!(peer.completes.get(),1);
        assert_eq!(r.0,1);
        let marker=dir.join(format!("{}.reservation","c".repeat(32)));
        assert_eq!(std::fs::read(&marker).unwrap(),b"released-batch-reservation-v1\n");
        std::fs::remove_file(marker).unwrap();
        std::fs::remove_dir(dir).unwrap();
    }

}
