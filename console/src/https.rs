//! Private, read-only browser entry point for the same bundle as Tauri.
use bytes::Bytes;
use http_body_util::{Full,BodyExt};
use hyper::{body::Incoming, header, Method, Request, Response, StatusCode};
use hyper_util::rt::{TokioIo, TokioTimer};
use rustls::{pki_types::CertificateDer, server::WebPkiClientVerifier, RootCertStore, ServerConfig};
use sha2::{Digest, Sha256};
use std::{convert::Infallible, fs, io::{self, BufReader, Read}, net::Ipv4Addr, path::{Path,PathBuf}, sync::Arc,time::Duration};
use tokio::{net::TcpListener, sync::Semaphore,time::timeout};
use tokio_rustls::TlsAcceptor;

type Reply = Response<Full<Bytes>>;
const LIMIT: usize = 8*1024*1024;
const CSP: &str = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
struct State { authority: String, bundle: PathBuf, projection: Option<microrunner_status_wire::projection::Projection>, paired_admin: bool }
fn invalid(message: &'static str) -> io::Error { io::Error::new(io::ErrorKind::InvalidInput,message) }
fn reply(code: StatusCode, kind: &'static str, data: impl Into<Bytes>) -> Reply {
    let mut r=Response::new(Full::new(data.into()));
    *r.status_mut()=code;
    for (key, value) in [("content-type",kind),("cache-control","no-store"),("connection","close"),
        ("content-security-policy",CSP),("x-content-type-options","nosniff"),("referrer-policy","no-referrer"),
        ("cross-origin-resource-policy","same-origin")] {
        r.headers_mut().insert(header::HeaderName::from_static(key),header::HeaderValue::from_static(value));
    }
    r
}
fn not_found() -> Reply { reply(StatusCode::NOT_FOUND,"text/plain","Not found") }
fn route(path: &str) -> bool { matches!(path,"/api/v1/status"|"/api/v1/runtime"|"/api/v1/system"|"/api/v1/setup") }
fn single(h: &header::HeaderMap, name: header::HeaderName, value: &str) -> bool {
    let mut fields=h.get_all(name).iter();
    fields.next().is_some_and(|v|v.as_bytes()==value.as_bytes()) && fields.next().is_none()
}
fn allowed<B>(req: &Request<B>, authority: &str) -> bool {
    let h=req.headers();
    // Browsers send Origin on same-origin module and crossorigin asset loads.
    // Match the exact HTTPS origin, without granting CORS or changing mTLS.
    let same_origin = !h.contains_key(header::ORIGIN)
        || single(h, header::ORIGIN, &format!("https://{authority}"));
    single(h,header::HOST,authority)
        && req.uri().authority().is_none() && req.uri().query().is_none()
        && !h.contains_key(header::TRANSFER_ENCODING) && same_origin
        && (!h.contains_key(header::CONTENT_LENGTH)||single(h,header::CONTENT_LENGTH,"0"))
        && !(route(req.uri().path()) && h.get_all("sec-fetch-site").iter().any(|v| matches!(v.as_bytes(),b"same-site"|b"cross-site")))
}
fn asset_name(name: &str) -> bool {
    !name.is_empty() && name.len() <= 161 && !name.starts_with('.')
        && name.bytes().all(|b|b.is_ascii_alphanumeric()||matches!(b,b'-'|b'_'|b'.'))
}
fn asset(base: &Path, path: &str) -> Reply {
    let rel=if path=="/" {"index.html"} else {
        let Some(name)=path.strip_prefix("/assets/") else {return not_found()};
        if !asset_name(name) {return not_found()}
        &path[1..]
    };
    let Ok(full)=base.join(rel).canonicalize() else {return not_found()};
    if !full.starts_with(base)||!full.is_file() {return not_found()}
    let kind=match full.extension().and_then(|v|v.to_str()) {
        Some("html")=>"text/html; charset=utf-8", Some("js")=>"text/javascript; charset=utf-8",
        Some("css")=>"text/css; charset=utf-8", Some("png")=>"image/png", Some("svg")=>"image/svg+xml",
        Some("ico")=>"image/x-icon", Some("woff2")=>"font/woff2", _=>return not_found(),
    };
    let Ok(file)=fs::File::open(full) else {return not_found()};
    let mut data=Vec::new();
    if file.take((LIMIT+1) as u64).read_to_end(&mut data).is_err() || data.len()>LIMIT {return not_found()}
    reply(StatusCode::OK,kind,data)
}
const ADMIN_ROUTE: &str = "/api/v1/admin/command";
const ADMIN_SOCKET: &str = "/run/microrunner-remote-admin.sock";
const ADMIN_LIMIT: usize=2048;
const TUNNEL_DRAFT_ROUTE: &str="/api/v1/admin/tunnel-drafts";
const TUNNEL_DRAFT_LIMIT:usize=32000;

fn admin_allowed<B>(req:&Request<B>,authority:&str)->Option<usize>{
    let h=req.headers();
    let limit=match req.uri().path(){ADMIN_ROUTE=>ADMIN_LIMIT,TUNNEL_DRAFT_ROUTE=>TUNNEL_DRAFT_LIMIT,_=>return None};
    if req.method()!=Method::POST || req.uri().authority().is_some() || req.uri().query().is_some()
        || !single(h,header::HOST,authority) || !single(h,header::ORIGIN,&format!("https://{authority}"))
        || !single(h,header::CONTENT_TYPE,"application/json")
        || !single(h,header::HeaderName::from_static("x-mr-worker-admin"),"1")
        || !single(h,header::HeaderName::from_static("sec-fetch-site"),"same-origin")
        || h.contains_key(header::TRANSFER_ENCODING) || h.contains_key(header::EXPECT) || h.contains_key(header::COOKIE) {return None}
    let mut fields=h.get_all(header::CONTENT_LENGTH).iter();
    let raw=fields.next()?.to_str().ok()?;
    if fields.next().is_some() || raw.is_empty() || raw.len()>if limit==ADMIN_LIMIT {4} else {5} || raw.starts_with('0') || !raw.bytes().all(|v|v.is_ascii_digit()){return None}
    let n=raw.parse::<usize>().ok()?;
    (n<=limit).then_some(n)
}

fn exchange_admin(pin:&str,raw:&[u8],draft:bool)->io::Result<Vec<u8>>{
    use std::{io::{BufRead,Write},net::Shutdown,os::unix::net::UnixStream};
    // Preserve the original JSON bytes so the broker rejects duplicate keys.
    // The fingerprint is from the verified TLS connection, never a body/header.
    let text=std::str::from_utf8(raw).map_err(io::Error::other)?;
    if text.contains(['\r','\n']) || !serde_json::from_slice::<serde_json::Value>(raw).map_err(io::Error::other)?.is_object(){
        return Err(invalid("Invalid Admin JSON command"));
    }
    let wire=format!("{{\"pin\":\"{pin}\",\"command\":{text}}}\n");
    let command:serde_json::Value=serde_json::from_slice(raw).map_err(io::Error::other)?;
    let action=command.get("action").and_then(|v|v.as_str());
    if draft!=(action==Some("tunnel-drafts")){return Err(invalid("Wrong operation scope"))}
    let endpoint=if draft{"/run/microrunner-tunnel-drafts-remote.sock"}else if action==Some("admin-support"){
        if command.get("mode").and_then(|v|v.as_str())!=Some("status"){return Err(invalid("Physical console required"))}
        "/run/microrunner-admin-support-remote.sock"
    }else if action==Some("virtualization"){
        "/run/microrunner-virtualization-remote.sock"
    }else{ADMIN_SOCKET};
    let mut socket=UnixStream::connect(endpoint)?;
    socket.set_write_timeout(Some(Duration::from_secs(3)))?;
    socket.set_read_timeout(Some(Duration::from_secs(24)))?;
    socket.write_all(wire.as_bytes())?;socket.shutdown(Shutdown::Write)?;
    let mut out=Vec::new();
    let cap=if draft{262144}else{81920};
    BufReader::new(socket.take((cap+1) as u64)).read_until(b'\n',&mut out)?;
    if out.len()>cap || !out.ends_with(b"\n") || !serde_json::from_slice::<serde_json::Value>(&out).map_err(io::Error::other)?.is_object(){
        return Err(invalid("Invalid Admin broker response"));
    }
    Ok(out)
}

async fn admin_command(req:Request<Incoming>,state:&State,digest:String)->Reply{
    if !state.paired_admin{return reply(StatusCode::METHOD_NOT_ALLOWED,"text/plain","Read only")}
    let Some(length)=admin_allowed(&req,&state.authority) else{return reply(StatusCode::BAD_REQUEST,"text/plain","Invalid request")};
    let draft=req.uri().path()==TUNNEL_DRAFT_ROUTE;
    let mut body=req.into_body();
    let data=timeout(Duration::from_secs(2),async{
        let mut raw=Vec::with_capacity(length);
        while let Some(frame)=body.frame().await{
            let Ok(frame)=frame else{return None};
            let Ok(data)=frame.into_data() else{return None};
            if raw.len()+data.len()>length{return None}
            raw.extend_from_slice(&data);
        }
        (raw.len()==length).then_some(raw)
    }).await;
    let Ok(Some(raw))=data else{return reply(StatusCode::BAD_REQUEST,"text/plain","Invalid request")};
    match tokio::task::spawn_blocking(move||exchange_admin(&digest,&raw,draft)).await{
        Ok(Ok(data))=>reply(StatusCode::OK,"application/json; charset=utf-8",data),
        _=>reply(StatusCode::SERVICE_UNAVAILABLE,"application/json; charset=utf-8",r#"{"state":"service_unavailable"}"#)
    }
}

async fn handle(req: Request<Incoming>, state: Arc<State>,digest:String) -> Result<Reply, Infallible> {
    if matches!(req.uri().path(),ADMIN_ROUTE|TUNNEL_DRAFT_ROUTE) {return Ok(admin_command(req,&state,digest).await)}
    if !allowed(&req,&state.authority) {return Ok(reply(StatusCode::BAD_REQUEST,"text/plain","Invalid request"))}
    if req.method()!=Method::GET {
        let mut r=reply(StatusCode::METHOD_NOT_ALLOWED,"text/plain","Read only");
        r.headers_mut().insert(header::ALLOW,header::HeaderValue::from_static("GET"));
        return Ok(r)
    }
    let path=req.uri().path();
    if !route(path) {return Ok(asset(&state.bundle,path))}
    let host=crate::sense::collect();
    let data=match path {
        "/api/v1/status"=>match &state.projection {
            Some(lab)=>microrunner_linux::worker_snapshot_with_control(&host,lab.read()),
            None=>microrunner_linux::worker_snapshot_for_viewer(&host),
        },
        "/api/v1/runtime"=>crate::runtime_snapshot(&host),
        "/api/v1/system"=>microrunner_linux::system_snapshot(&host),
        _=>microrunner_linux::setup::snapshot(&host),
    };
    Ok(reply(StatusCode::OK,"application/json; charset=utf-8",data))
}
fn certificates(path: &str) -> io::Result<Vec<CertificateDer<'static>>> {
    rustls_pemfile::certs(&mut BufReader::new(fs::File::open(path)?)).collect()
}
pub(crate) fn private_bind(ip: Ipv4Addr) -> bool {let [a,b,..]=ip.octets(); ip.is_loopback()||ip.is_private()||(a==100&&(64..128).contains(&b))}
pub(crate) fn dns_name(name: &str) -> bool {
    name.len()<=253 && name.split('.').all(|s| !s.is_empty() && s.len()<=63 && !s.starts_with('-') && !s.ends_with('-')
        && s.bytes().all(|b|b.is_ascii_lowercase()||b.is_ascii_digit()||b==b'-'))
}
pub fn serve(args: &[String]) -> io::Result<()> {
    let [bind,name,bundle,cert,key,ca,allowlist,lab @ ..]=args else {
        return Err(invalid("Use: serve-https PRIVATE_IPV4 HOSTNAME BUNDLE CERT KEY OPERATOR_CA CERT_HASH_FILE [LAB_STATUS_DIRECTORY STATUS_UID STATUS_GID]"));
    };
    let ip:Ipv4Addr=bind.parse().map_err(|_|invalid("Expected private IPv4 address"))?;
    if !private_bind(ip)||!dns_name(name) {return Err(invalid("Expected a private address and exact DNS name"))}
    let bundle=Path::new(bundle).canonicalize()?;
    if !bundle.join("index.html").is_file()||!bundle.join("assets").is_dir(){return Err(invalid("Shared UI build missing"))}
    let pins=fs::read_to_string(allowlist)?.lines().map(str::to_owned).collect::<Vec<_>>();
    if !(1..=16).contains(&pins.len())||pins.iter().any(|p|p.len()!=64||!p.bytes().all(|b|b.is_ascii_digit()||(b'a'..=b'f').contains(&b))){
        return Err(invalid("Expected one to sixteen lowercase operator certificate fingerprints"));
    }
    let parse_id=|s:&str| s.parse::<u32>().map_err(|_|invalid("Expected numeric projection owner/group"));
    let (paired_admin,lab)=if lab.last().is_some_and(|v|v=="--paired-admin"){(true,&lab[..lab.len()-1])}else{(false,lab)};
    let projection=match lab {
        []=>None,
        [status,writer,group]=>Some(microrunner_status_wire::projection::Projection::new(status.into(),parse_id(writer)?,parse_id(group)?)?),
        _=>return Err(invalid("Expected complete optional lab projection arguments")),
    };
    let mut roots=RootCertStore::empty();
    for c in certificates(ca)? {roots.add(c).map_err(io::Error::other)?;}
    let provider=Arc::new(rustls::crypto::ring::default_provider());
    let verifier=WebPkiClientVerifier::builder_with_provider(Arc::new(roots),Arc::clone(&provider)).build().map_err(io::Error::other)?;
    let key=rustls_pemfile::private_key(&mut BufReader::new(fs::File::open(key)?))?.ok_or_else(||invalid("TLS key missing"))?;
    let config=ServerConfig::builder_with_provider(provider).with_safe_default_protocol_versions().map_err(io::Error::other)?.with_client_cert_verifier(verifier)
        .with_single_cert(certificates(cert)?,key).map_err(io::Error::other)?;
    let acceptor=TlsAcceptor::from(Arc::new(config));
    let state=Arc::new(State{authority:format!("{name}:18799"),bundle,projection,paired_admin});
    tokio::runtime::Builder::new_current_thread().enable_all().build()?.block_on(async {
        let listener=TcpListener::bind((ip,18799)).await?;
        let slots=Arc::new(Semaphore::new(8));
        eprintln!("MicroRunner private browser fallback: https://{}/",state.authority);
        loop {
            let (socket,_)=listener.accept().await?;
            let Ok(permit)=Arc::clone(&slots).try_acquire_owned() else {continue};
            let (acceptor,state,pins)=(acceptor.clone(),Arc::clone(&state),pins.clone());
            tokio::spawn(async move {
                let _permit=permit;
                let Ok(Ok(tls))=timeout(Duration::from_secs(4),acceptor.accept(socket)).await else{return};
                let Some(leaf)=tls.get_ref().1.peer_certificates().and_then(|chain|chain.first()) else{return};
                let digest=format!("{:x}",Sha256::digest(leaf.as_ref()));
                if !pins.iter().any(|pin|pin==&digest){return}
                let mut http=hyper::server::conn::http1::Builder::new();
                http.timer(TokioTimer::new()).header_read_timeout(Duration::from_secs(3)).keep_alive(false).max_headers(32).max_buf_size(8192);
                let duration=if state.paired_admin{30}else{5};
                let _=timeout(Duration::from_secs(duration),http.serve_connection(TokioIo::new(tls),hyper::service::service_fn(move|r|handle(r,Arc::clone(&state),digest.clone())))).await;
            });
        }
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn admin_gate_requires_exact_browser_origin_and_bounded_command(){
        let host="192.168.18.16:18799";
        let request=||Request::builder().method("POST").uri(ADMIN_ROUTE).header(header::HOST,host)
            .header(header::ORIGIN,format!("https://{host}")).header(header::CONTENT_TYPE,"application/json")
            .header("x-mr-worker-admin","1").header("sec-fetch-site","same-origin").header(header::CONTENT_LENGTH,"28");
        assert_eq!(admin_allowed(&request().body(()).unwrap(),host),Some(28));
        for extra in ["cookie","transfer-encoding","expect","origin","content-length","x-mr-worker-admin"]{
            assert!(admin_allowed(&request().header(extra,"x").body(()).unwrap(),host).is_none());
        }
        assert!(admin_allowed(&request().uri("/api/v1/admin/command?x=1").body(()).unwrap(),host).is_none());
    }
    #[test] fn tunnel_draft_gate_keeps_existing_command_limit(){
        let host="192.168.18.16:18799";
        let request=|route:&str,len:&str|Request::builder().method("POST").uri(route).header(header::HOST,host)
            .header(header::ORIGIN,format!("https://{host}")).header(header::CONTENT_TYPE,"application/json")
            .header("x-mr-worker-admin","1").header("sec-fetch-site","same-origin").header(header::CONTENT_LENGTH,len);
        assert_eq!(admin_allowed(&request(TUNNEL_DRAFT_ROUTE,"32000").body(()).unwrap(),host),Some(32000));
        assert!(admin_allowed(&request(ADMIN_ROUTE,"32000").body(()).unwrap(),host).is_none());
        assert!(admin_allowed(&request(TUNNEL_DRAFT_ROUTE,"32001").body(()).unwrap(),host).is_none());
        assert!(admin_allowed(&request(TUNNEL_DRAFT_ROUTE,"0032").body(()).unwrap(),host).is_none());
        assert!(exchange_admin("fixture",br#"{"action":"tunnel-drafts","mode":"status"}"#,false).is_err());
        assert!(exchange_admin("fixture",br#"{"action":"status"}"#,true).is_err());
    }
    #[test] fn browser_origin_is_exact_and_single() {
        let authority = "192.168.18.16:18799";
        for path in ["/assets/index-ci.js", "/assets/index-ci.css", "/api/v1/system"] {
            let build = || Request::builder().uri(path).header(header::HOST, authority);
            assert!(allowed(&build().body(()).unwrap(), authority));
            assert!(allowed(&build().header(header::ORIGIN, "https://192.168.18.16:18799").body(()).unwrap(), authority));
            for rejected in ["null", "http://192.168.18.16:18799", "https://192.168.18.16",
                             "https://another.test:18799", "https://192.168.18.16:18799/"] {
                assert!(!allowed(&build().header(header::ORIGIN, rejected).body(()).unwrap(), authority));
            }
            assert!(!allowed(&build().header(header::ORIGIN, "https://192.168.18.16:18799")
                        .header(header::ORIGIN, "https://192.168.18.16:18799").body(()).unwrap(), authority));
        }
        let crossed = Request::builder().uri("/api/v1/system").header(header::HOST, authority)
                    .header("sec-fetch-site", "cross-site").body(()).unwrap();
        assert!(!allowed(&crossed, authority));
    }
    #[test] fn private_hosts_and_fixed_assets() {
        for ip in ["127.0.0.1","192.168.10.2","100.80.0.1"] {assert!(private_bind(ip.parse().unwrap()));}
        for ip in ["0.0.0.0","8.8.8.8","169.254.0.1","255.255.255.255"] {assert!(!private_bind(ip.parse().unwrap()));}
        assert!(dns_name("worker.example.test")&&asset_name("index-KX1.js"));
        assert!(!dns_name("Bad.example")&&!asset_name("../key")&&!asset_name("%2e%2e")&&!asset_name(".secret"));
    }
}
