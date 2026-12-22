//! Word PDF uses the existing separate bounded artifact ABI, not the PNG/XLSX ledger.
use ring::{digest,signature};
use serde_json::{json,Value};
use std::io::{self,Read};

const MAX_PDF: usize = 12 * 1024 * 1024;
const CHUNK: usize = 65_536;
const MAX_RECEIPT: usize = 4096;
const DOMAIN: &[u8] = b"microrunner-podman-customer-receipt-v1\0";

#[derive(Clone,Copy)]
pub struct Expected<'a> {
    pub job: &'a str, pub worker: &'a str, pub manifest: &'a str,
    pub release: &'a str, pub owner: &'a str, pub input: &'a str,
    pub worker_proof: &'a str, pub qualification: &'a str,
    pub issued: u64, pub deadline: u64, pub pinned_peer: &'a [u8;32],
}

fn invalid() -> io::Error { io::Error::new(io::ErrorKind::InvalidData,"Unverified Word artifact or receipt") }
fn clock() -> io::Error { io::Error::new(io::ErrorKind::TimedOut,"Word artifact lease expired") }
fn hex(value:&str,n:usize)->bool {
    value.len()==n && value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn timestamp(t:u64)->bool { t>0 && t<(1<<53) }
fn live(e:&Expected<'_>,now:u64)->io::Result<()> {
    if timestamp(now) && e.issued<=now && now<e.deadline {Ok(())} else {Err(clock())}
}

fn required(e:&Expected<'_>,finished:u64,digest:&str)->Value {
    json!({"schema":1,"job":e.job,"executor":e.worker,"service":"word-to-pdf",
        "variant":"customer-docx-to-pdf-v1","runtime":"linux-podman",
        "manifest_sha256":e.manifest,"release_sha256":e.release,"owner_digest":e.owner,
        "input_sha256":e.input,"worker_proof_sha256":e.worker_proof,
        "qualification_sha256":e.qualification,"fixture_only":false,
        "finished_at":finished,"output_sha256":digest})
}

pub fn verified_pdf<R:Read>(mut input:R,n:usize,receipt:&[u8],e:&Expected<'_>,
                             mut now:impl FnMut()->u64) -> io::Result<Vec<u8>> {
    let at=now();
    if !(12..=MAX_PDF).contains(&n) || receipt.is_empty() || receipt.len()>MAX_RECEIPT
        || !hex(e.job,32) || !hex(e.worker,32)
        || [e.manifest,e.release,e.owner,e.input,e.worker_proof,e.qualification].iter().any(|h| !hex(h,64))
        || !timestamp(e.issued) || !timestamp(e.deadline) || e.deadline<=e.issued || e.deadline-e.issued>60 {
        return Err(invalid());
    }
    live(e,at)?;
    let doc:Value=serde_json::from_slice(receipt).map_err(|_|invalid())?;
    if doc.as_object().map(|o|o.len())!=Some(2) || doc.to_string().as_bytes()!=receipt {
        return Err(invalid()); // rejects reordered, duplicate or widened envelopes
    }
    let record=&doc["record"];
    let finished=record["finished_at"].as_u64().filter(|t| e.issued<=*t && *t<=at).ok_or_else(invalid)?;
    let output=record["output_sha256"].as_str().filter(|v|hex(v,64)).ok_or_else(invalid)?;
    let sig=doc["signature"].as_str().filter(|v|hex(v,128)).ok_or_else(invalid)?;
    if record!=&required(e,finished,output) { return Err(invalid()); }
    let sig=(0..128).step_by(2).map(|i|u8::from_str_radix(&sig[i..i+2],16))
        .collect::<Result<Vec<_>,_>>().map_err(|_|invalid())?;
    signature::UnparsedPublicKey::new(&signature::ED25519,e.pinned_peer)
        .verify(&[DOMAIN,record.to_string().as_bytes()].concat(),&sig).map_err(|_|invalid())?;
    let mut body=Vec::with_capacity(n);
    let mut hasher=digest::Context::new(&digest::SHA256);
    let mut buf=vec![0;CHUNK];
    while body.len()<n {
        live(e,now())?;
        let take=(n-body.len()).min(CHUNK);
        let read=input.read(&mut buf[..take])?;
        if read==0 {return Err(invalid());}
        body.extend_from_slice(&buf[..read]);
        hasher.update(&buf[..read]);
    }
    live(e,now())?;
    if input.read(&mut buf[..1])?!=0 { return Err(invalid()); }
    live(e,now())?;
    let found:String=hasher.finish().as_ref().iter().map(|b|format!("{b:02x}")).collect();
    let tail=body.iter().rposition(|b| !b.is_ascii_whitespace()).map_or(&[][..],|i|&body[..=i]);
    if found!=output || !body.starts_with(b"%PDF-") || !tail.ends_with(b"%%EOF") {
        return Err(invalid());
    }
    Ok(body)
}

#[cfg(test)]
mod tests {
    use super::*;
    use ring::{rand::SystemRandom,signature::{Ed25519KeyPair,KeyPair}};
    fn fixture(f:impl FnOnce(Expected<'_>,Vec<u8>,Vec<u8>)) {
        let pkcs=Ed25519KeyPair::generate_pkcs8(&SystemRandom::new()).unwrap();
        let signer=Ed25519KeyPair::from_pkcs8(pkcs.as_ref()).unwrap();
        let pin=signer.public_key().as_ref().try_into().unwrap();
        let h="1".repeat(64);
        let id="2".repeat(32);
        let e=Expected {job:&id,worker:&id,manifest:&h,release:&h,owner:&h,input:&h,worker_proof:&h,
            qualification:&h,issued:100,deadline:130,pinned_peer:pin};
        let mut pdf=b"%PDF-1.7\n".to_vec();
        pdf.resize(MAX_PDF-6,b'x');
        pdf.extend_from_slice(b"%%EOF\n");
        let digest:String=digest::digest(&digest::SHA256,&pdf).as_ref().iter().map(|b|format!("{b:02x}")).collect();
        let record=required(&e,105,&digest);
        let sig:String=signer.sign(&[DOMAIN,record.to_string().as_bytes()].concat()).as_ref()
            .iter().map(|b|format!("{b:02x}")).collect();
        f(e,pdf,json!({"record":record,"signature":sig}).to_string().into_bytes());
    }

    #[test]
    #[ignore = "requires fresh isolated Python Word broker artifact"]
    fn verifies_native_review_broker_artifact() {
        let dir=std::path::PathBuf::from(std::env::var_os("MR_DEBIAN_WORD_REVIEW_DIR").unwrap());
        let read=std::fs::read(dir.join("binding.json")).unwrap();
        assert!(read.len()<4096);
        let context:Value=serde_json::from_slice(&read).unwrap();
        let field=|name:&str| context[name].as_str().unwrap();
        let public=field("public");
        assert!(hex(public,64));
        let mut key=[0u8;32];
        for (i,byte) in key.iter_mut().enumerate(){*byte=u8::from_str_radix(&public[i*2..i*2+2],16).unwrap();}
        let e=Expected{job:field("job"),worker:field("worker"),manifest:field("manifest"),
            release:field("release"),owner:field("owner"),input:field("input"),worker_proof:field("worker_proof"),
            qualification:field("qualification"),issued:context["issued"].as_u64().unwrap(),
            deadline:context["deadline"].as_u64().unwrap(),pinned_peer:&key};
        let at=context["now"].as_u64().unwrap();
        let receipt=std::fs::read(dir.join("receipt.json")).unwrap();
        let pdf=std::fs::File::open(dir.join("artifact.pdf")).unwrap();
        let n=usize::try_from(pdf.metadata().unwrap().len()).unwrap();
        let result=verified_pdf(pdf,n,&receipt,&e,||at).unwrap();
        assert_eq!(result.len(),n);
        println!("NATIVE_WORD_RUST_SIGNED_ARTIFACT_ACCEPTED");
    }

    #[test]
    fn full_word_artifact_limit_is_separate_from_smaller_native_job_ledger() {
        fixture(|e,pdf,receipt| assert_eq!(verified_pdf(&pdf[..],pdf.len(),&receipt,&e,||108).unwrap(),pdf));
    }
    #[test]
    fn refuses_expired_foreign_or_changed_word_artifact() {
        fixture(|e,mut pdf,receipt| {
            assert_eq!(verified_pdf(&pdf[..],pdf.len(),&receipt,&e,||130).unwrap_err().kind(),io::ErrorKind::TimedOut);
            assert!(verified_pdf(&pdf[..],pdf.len()-1,&receipt,&e,||109).is_err());
            let foreign=[0;32];
            assert!(verified_pdf(&pdf[..],pdf.len(),&receipt,&Expected{pinned_peer:&foreign,..e},||109).is_err());
            pdf[20]=b'q';
            assert!(verified_pdf(&pdf[..],pdf.len(),&receipt,&e,||109).is_err());
        });
    }
    #[test]
    fn checks_lease_during_bounded_read_and_rejects_wrong_owner() {
        fixture(|e,pdf,receipt| {
            let mut at=105;
            assert_eq!(verified_pdf(&pdf[..],pdf.len(),&receipt,&e,||{at+=1;at}).unwrap_err().kind(),io::ErrorKind::TimedOut);
            let other="8".repeat(64);
            assert!(verified_pdf(&pdf[..],pdf.len(),&receipt,&Expected{owner:&other,..e},||109).is_err());
        });
    }
}
