//! Offline TLS integration. Only an explicitly started loopback fixture may respond.
use crate::recipe_versions::{verify_published_recipe, RecipeReleaseCache, Block};
use base64::{engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD}, Engine as _};
use reqwest::{blocking::Client, redirect::Policy, Certificate, StatusCode};
use serde::Deserialize;
use std::{io::Read, time::Duration};

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct SignedOffer { raw_b64: String, sig_b64: String, artifact_b64: String }

#[test]
#[ignore = "requires a disposable Kamaji loopback TLS fixture"]
fn authorized_discovery_stages_exact_release_without_activation() {
    let read=|name|std::env::var(name).expect("disposable fixture variable");
    let port=read("MR_RECIPE_TEST_PORT").parse::<u16>().expect("fixture port");
    assert!(port>=1024);
    let base=format!("https://127.0.0.1:{port}/offline-test/recipe");
    let token=read("MR_RECIPE_TEST_TOKEN");
    assert_eq!(URL_SAFE_NO_PAD.decode(&token).unwrap().len(),32);
    let key=STANDARD.decode(read("MR_RECIPE_TEST_PIN")).unwrap();
    let ca=std::fs::read(read("MR_RECIPE_TEST_CA")).unwrap();
    assert!(ca.len()<=8192);
    let ca=Certificate::from_pem(&ca).unwrap();
    let build=||Client::builder().https_only(true).no_proxy().redirect(Policy::none())
        .tls_built_in_root_certs(false).connect_timeout(Duration::from_secs(2)).timeout(Duration::from_secs(4));
    assert!(build().build().unwrap().get(&base).send().is_err());
    let client=build().add_root_certificate(ca).build().unwrap();
    assert_eq!(client.get(&base).send().unwrap().status(),StatusCode::FORBIDDEN);
    assert_eq!(client.get(&base).bearer_auth(&token).send().unwrap().status(),StatusCode::FORBIDDEN);
    assert_eq!(client.get(format!("{base}/wrong-platform")).bearer_auth(&token).send().unwrap().status(),StatusCode::NOT_FOUND);
    let response=client.get(&base).bearer_auth(&token).send().unwrap();
    assert_eq!(response.status(),StatusCode::OK);
    assert_eq!(response.headers().get(reqwest::header::CONTENT_TYPE).unwrap(),"application/json");
    let mut bytes=Vec::new();
    response.take(8193).read_to_end(&mut bytes).unwrap();
    assert!(bytes.len()<=8192);
    let offer:SignedOffer=serde_json::from_slice(&bytes).unwrap();
    let raw=STANDARD.decode(offer.raw_b64).unwrap();
    let sig=STANDARD.decode(offer.sig_b64).unwrap();
    let artifact=STANDARD.decode(offer.artifact_b64).unwrap();
    let scope=("image-reducer","linux-amd64","linux-podman","test");
    let v=verify_published_recipe(&raw,&sig,key.as_slice().try_into().unwrap(),100,scope).unwrap();
    assert_eq!(verify_published_recipe(&raw,&sig,key.as_slice().try_into().unwrap(),100,
        ("image-reducer","linux-amd64","linux-podman","live")).unwrap_err(),Block::Scope);
    let mut cache=RecipeReleaseCache::default();
    assert_eq!(cache.stage(v.clone(),b"wrong bytes",100),Err(Block::Artifact));
    let id=cache.stage(v,&artifact,100).unwrap().to_owned();
    assert_eq!(id,read("MR_RECIPE_TEST_RELEASE"));
    assert_eq!(cache.pin_active(100),Err(Block::NotActive));
    for _ in 0..2 {
        assert_eq!(client.get(&base).bearer_auth(&token).send().unwrap().status(),StatusCode::FORBIDDEN);
    }
    println!("RUST_KAMAJI_TLS_SIGNED_DISCOVERY_PASS; NO_ACTIVATION_OR_DISPATCH");
}
