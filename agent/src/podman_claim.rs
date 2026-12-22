//! Validate a claim from the exact offline Kamaji review protocol.
//! This module never runs containers, stores leases, or enables dispatch.
use base64::{Engine as _, engine::general_purpose::STANDARD};
use ring::{digest, signature};
use serde::Deserialize;
use serde_json::json;

const DOMAIN: &[u8] = b"microrunner-podman-customer-claim-v1\0";
const MAX_INPUT: usize = 4_000_000;
const MAX_WIRE: usize = 5_340_000;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Reply {
    schema: u8,
    #[serde(deserialize_with = "explicit_job")]
    job: Option<Claim>,
}

fn explicit_job<'de, D: serde::Deserializer<'de>>(d: D) -> Result<Option<Claim>, D::Error> {
    Option::<Claim>::deserialize(d)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Claim {
    job_id: String, service: String, variant: String,
    manifest_sha256: String, release_sha256: String, runtime: String,
    signature: String, lease: String, lease_until: u64, input_b64: String,
}

pub struct Scope<'a> {
    pub service: &'a str, pub variant: &'a str,
    pub manifest_sha256: &'a str, pub release_sha256: &'a str,
}

pub struct Context<'a> {
    pub worker: &'a str, pub build: &'a str, pub nonce: &'a str,
    pub current_unix_seconds: u64, pub kamaji_public_key: &'a [u8; 32],
    pub scopes: &'a [Scope<'a>],
}

pub struct Verified {
    pub worker: String, pub build: String, pub manifest_sha256: String, pub release_sha256: String,
    pub job_id: String, pub lease: String, pub lease_until: u64,
    pub service: String, pub variant: String, pub input: Vec<u8>,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rejected { Encoding, Context, Scope, Expired, Signature }

fn lower_hex(value: &str, n: usize) -> bool {
    value.len() == n && value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn scope_word(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.as_bytes()[0].is_ascii_alphanumeric()
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"_-".contains(&b))
}
fn sha256(value: &[u8]) -> String {
    digest::digest(&digest::SHA256, value).as_ref().iter().map(|b| format!("{b:02x}")).collect()
}
fn signed_bytes(c: &Context<'_>, job: &Claim, source_hash: &str) -> Vec<u8> {
    let wire = json!([c.worker, c.build, job.job_id, job.lease, job.service, job.variant,
        job.manifest_sha256, job.release_sha256, source_hash, job.lease_until, c.nonce]);
    [DOMAIN, wire.to_string().as_bytes()].concat()
}

pub fn verify(wire: &[u8], c: &Context<'_>) -> Result<Option<Verified>, Rejected> {
    if wire.len() > MAX_WIRE { return Err(Rejected::Encoding); }
    if !lower_hex(c.worker, 32) || !lower_hex(c.build, 64) || !lower_hex(c.nonce, 32) || c.nonce.as_bytes().iter().all(|b| *b == b'0')
        || c.scopes.is_empty() || c.scopes.len() > 64
        || c.scopes.iter().any(|s| !scope_word(s.service) || !scope_word(s.variant)
            || !lower_hex(s.manifest_sha256, 64) || !lower_hex(s.release_sha256, 64)) {
        return Err(Rejected::Context);
    }
    // Keep the envelope closed, and require job to be explicitly null or present.
    let mut deserializer = serde_json::Deserializer::from_slice(wire);
    let reply = Reply::deserialize(&mut deserializer).map_err(|_| Rejected::Encoding)?;
    deserializer.end().map_err(|_| Rejected::Encoding)?;
    if reply.schema != 1 { return Err(Rejected::Encoding); }
    let Some(job) = reply.job else { return Ok(None); };
    if job.runtime != "linux-podman" ||
        c.scopes.iter().filter(|s| job.service == s.service && job.variant == s.variant
            && job.manifest_sha256 == s.manifest_sha256 && job.release_sha256 == s.release_sha256).count() != 1 {
        return Err(Rejected::Scope);
    }
    if job.lease_until <= c.current_unix_seconds || job.lease_until > c.current_unix_seconds.saturating_add(60) {
        return Err(Rejected::Expired);
    }
    if !lower_hex(&job.job_id, 32) || !lower_hex(&job.lease, 64) || !lower_hex(&job.signature, 128)
        || job.input_b64.len() > MAX_INPUT.div_ceil(3) * 4 {
        return Err(Rejected::Encoding);
    }
    let input = STANDARD.decode(&job.input_b64).map_err(|_| Rejected::Encoding)?;
    if input.is_empty() || input.len() > MAX_INPUT || STANDARD.encode(&input) != job.input_b64 {
        return Err(Rejected::Encoding);
    }
    let signature = (0..128).step_by(2).map(|i| u8::from_str_radix(&job.signature[i..i+2], 16))
        .collect::<Result<Vec<_>,_>>().map_err(|_| Rejected::Encoding)?;
    signature::UnparsedPublicKey::new(&signature::ED25519, c.kamaji_public_key)
        .verify(&signed_bytes(c,&job,&sha256(&input)), &signature).map_err(|_| Rejected::Signature)?;
    Ok(Some(Verified {worker:c.worker.into(),build:c.build.into(),manifest_sha256:job.manifest_sha256,release_sha256:job.release_sha256,
                      job_id:job.job_id,lease:job.lease,lease_until:job.lease_until,
                      service:job.service,variant:job.variant,input}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::{rand::SystemRandom, signature::{Ed25519KeyPair, KeyPair}};

    fn with_fixture(f: impl FnOnce(&Context<'_>, serde_json::Value)) {
        let key_doc=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let key=Ed25519KeyPair::from_pkcs8(key_doc.as_ref()).unwrap();
        let pub_key=key.public_key().as_ref().try_into().unwrap();
        let worker="1".repeat(32);
        let build="2".repeat(64);
        let nonce="3".repeat(32);
        let manifest="4".repeat(64);
        let release="5".repeat(64);
        let scopes=[Scope { service:"image-reducer", variant:"png", manifest_sha256:&manifest, release_sha256:&release }];
        let c=Context { worker:&worker, build:&build, nonce:&nonce, current_unix_seconds:1000,
            kamaji_public_key:pub_key, scopes:&scopes };
        let input=b"synthetic review fixture";
        let mut job=json!({"job_id":"6".repeat(32),"lease":"7".repeat(64),"lease_until":1030,
            "service":"image-reducer","variant":"png","manifest_sha256":manifest,"release_sha256":release,
            "signature":"","runtime":"linux-podman","input_b64":STANDARD.encode(input)});
        let claim:Claim=serde_json::from_value(job.clone()).unwrap();
        job["signature"]=json!(key.sign(&signed_bytes(&c,&claim,&sha256(input))).as_ref()
            .iter().map(|b| format!("{b:02x}")).collect::<String>());
        f(&c,job);
    }

    fn encode(job: &serde_json::Value) -> Vec<u8> {
        json!({"schema":1,"job":job}).to_string().into_bytes()
    }

    #[test]
    #[ignore = "requires the exact separately generated offline Kamaji handler fixture"]
    fn accepts_actual_python_review_handler_claim() {
        let path=std::env::var_os("MR_KAMAJI_OFFLINE_CLAIM_FIXTURE").expect("fixture path");
        let source=std::fs::read(path).expect("read fixture");
        assert!(source.len()<32_768);
        let bundle:serde_json::Value=serde_json::from_slice(&source).unwrap();
        let text=|key:&str| bundle[key].as_str().unwrap();
        let exact_review=text("source_revision");
        let (service,variant,length,pin,name) = match exact_review {
            "901e69b9a251ceb1bc09d85b3d99b641a8f303f8" |
            "native-portal-proof:15769ffe9dbda54de4ce7b3fefc939299433987230071df57c9c01b732eaba7d" =>
                ("image-reducer","still-image-to-png-v1",162,
                 "a423f48ecf1ca5174a6eb12eecf0a3d1bcc1d9958e02d1b18fe7df24516ec254","verified-kamaji-fixture.png"),
            "native-portal-xlsx-proof:3ddebe47df19f530b91a9ead38a21d9e1cbb575e0814023deab5fc7c796f19bf" =>
                ("data-to-excel","closed-plain-xlsx-v1",340,
                 "167805703eaf7e2305afcc2ff5d4249fcf97dfa5fa4a353d9283c5191b177084","verified-kamaji-fixture.json"),
            "native-portal-proof:15769ffe9dbda54de4ce7b3fefc939299433987230071df57c9c01b732eaba7d:jpeg" =>
                ("image-reducer","still-image-to-png-v1",1216,
                 "5782be1ca45361e4403c3758e75e07f004a36e83fd6da505dc2c62f13bf03314","verified-kamaji-fixture.jpg"),
            "native-portal-proof:15769ffe9dbda54de4ce7b3fefc939299433987230071df57c9c01b732eaba7d:webp" =>
                ("image-reducer","still-image-to-png-v1",170,
                 "60580e0ee42203d02fe5a87c2e2189dd42fde17abd17d2c5551a011fe6e7579a","verified-kamaji-fixture.webp"),
            _ => panic!("Unapproved offline test fixture"),
        };
        let hex_key=text("server_public");
        assert!(lower_hex(hex_key,64));
        let mut key=[0u8;32];
        for (i,byte) in key.iter_mut().enumerate() {
            *byte=u8::from_str_radix(&hex_key[i*2..i*2+2],16).unwrap();
        }
        let scopes=[Scope {service,variant,
            manifest_sha256:text("manifest"),release_sha256:text("release")}];
        let c=Context {worker:text("worker"),build:text("build"),nonce:text("nonce"),
            current_unix_seconds:bundle["at"].as_u64().unwrap(),kamaji_public_key:&key,scopes:&scopes};
        let exact=bundle["reply"].to_string();
        let verified=verify(exact.as_bytes(),&c).unwrap().unwrap();
        assert_eq!(sha256(&verified.input),text("payload_sha256"));
        assert_eq!((&verified.service[..],&verified.variant[..]),(service,variant));
        let unaffiliated_key=[17;32];
        let wrong=Context {kamaji_public_key:&unaffiliated_key,..c};
        assert_eq!(verify(exact.as_bytes(),&wrong).err(),Some(Rejected::Signature));
        if let Some(out) = std::env::var_os("MR_KAMAJI_OFFLINE_VERIFIED_FIXTURE_OUTPUT") {
            use std::{io::Write, os::unix::fs::OpenOptionsExt};
            assert_eq!(sha256(&verified.input),pin);
            assert_eq!(verified.input.len(),length);
            // This is deliberately a synthetic, isolated fixture grant; never
            // promote it to released evidence or package it in the control agent.
            if let Some(state)=std::env::var_os("MR_KAMAJI_OFFLINE_RESERVATION_DIR") {
                use crate::runtime_admission::{AdmissionMode,Evidence,Inputs,Lane};
                use crate::offline_reservation::{reserve,Blocked};
                let lane=Lane{service,variant,worker:c.worker,build:c.build,
                    runtime_manifest:text("manifest"),release:text("release")};
                let mode=AdmissionMode::OfflineFixture;
                let proof=Evidence{lane,valid_from:c.current_unix_seconds,expires_at:verified.lease_until,mode};
                let grant=||Inputs{mode,operator_opt_in:true,capacity_ok:true,consecutive_checkins:2,
                    control_fresh:true,rootless_delegated:true,expected:lane,qualification:Some(proof),
                    authorization:Some(proof),now:c.current_unix_seconds};
                let state=std::path::PathBuf::from(state);
                let path=std::path::PathBuf::from(&out);
                assert_eq!(state.parent(),path.parent());
                reserve(&state,&verified,grant()).expect("exact offline fixture reservation");
                assert!(matches!(reserve(&state,&verified,grant()),Err(Blocked::AlreadyReserved)));
                println!("DEBIAN_NATIVE_REPLAY_FENCE_PASS; NO_DUPLICATE_LAUNCH");
            }
            let path=std::path::PathBuf::from(out);
            assert_eq!(path.file_name().and_then(|v|v.to_str()),Some(name));
            let mut file=std::fs::OpenOptions::new().create_new(true).write(true).mode(0o600)
                .open(path).expect("new lab verification target");
            file.write_all(&verified.input).unwrap();
            file.sync_all().unwrap();
        }
        println!("DEBIAN_RUST_ACCEPTED_EXACT_KAMAJI_REVIEW_CLAIM; FOREIGN_KEY_DENIED");
    }

    #[test]
    fn authentic_pinned_job_and_null_poll() {
        with_fixture(|c,job| {
            let found=verify(&encode(&job),c).unwrap().unwrap();
            assert_eq!(found.job_id,"6".repeat(32));
            assert_eq!(found.lease,"7".repeat(64));
            assert_eq!(found.lease_until,1030);
            assert_eq!((&found.service[..],&found.variant[..]),("image-reducer","png"));
            assert_eq!(found.input,b"synthetic review fixture");
            assert!(verify(br#"{"schema":1,"job":null}"#,c).unwrap().is_none());
        });
    }

    #[test]
    fn refuses_changed_claim_and_context() {
        with_fixture(|c,mut job| {
            job["input_b64"]=json!(STANDARD.encode(b"different input"));
            assert_eq!(verify(&encode(&job),c).err(),Some(Rejected::Signature));
            job["runtime"]=json!("standalone");
            assert_eq!(verify(&encode(&job),c).err(),Some(Rejected::Scope));
        });
        with_fixture(|c,mut job| {
            job["lease_until"]=json!(1061);
            assert_eq!(verify(&encode(&job),c).err(),Some(Rejected::Expired));
        });
    }

    #[test]
    fn binds_readiness_nonce_worker_build_and_expiry() {
        with_fixture(|c,job| {
            let nonce="8".repeat(32);
            let worker="9".repeat(32);
            let build="0".repeat(64);
            for altered in [
                Context {nonce:&nonce,..*c},
                Context {worker:&worker,..*c},
                Context {build:&build,..*c},
            ] {
                assert_eq!(verify(&encode(&job),&altered).err(),Some(Rejected::Signature));
            }
            for now in [1030,1031] {
                assert_eq!(verify(&encode(&job),&Context {current_unix_seconds:now,..*c}).err(),
                    Some(Rejected::Expired));
            }
        });
    }

    #[test]
    fn refuses_duplicate_and_unrecognized_wire_fields() {
        with_fixture(|c,_| {
            assert_eq!(verify(br#"{"schema":1,"schema":1,"job":null}"#,c).err(),Some(Rejected::Encoding));
            assert_eq!(verify(br#"{"schema":1,"job":null,"unused":1}"#,c).err(),Some(Rejected::Encoding));
            assert_eq!(verify(br#"{"schema":1}"#,c).err(),Some(Rejected::Encoding));
        });
    }
}
