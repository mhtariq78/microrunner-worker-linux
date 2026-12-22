//! Read-only local diagnostic transport. No commands run on HTTP requests.
use bytes::Bytes;
use http_body_util::Full;
use hyper::{body::Incoming, header, service::service_fn, Method, Request, Response, StatusCode};
use hyper_util::rt::{TokioIo, TokioTimer};
use std::{convert::Infallible, io, path::PathBuf, sync::Arc, time::Duration};
use tokio::{net::TcpListener, sync::Semaphore, time::timeout};

pub const ADDRESS: &str = "127.0.0.1:18798";
const CONTENT_SECURITY: &str = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

fn reply(status: StatusCode, content_type: &'static str, body: String) -> Response<Full<Bytes>> {
    let mut response = Response::new(Full::new(Bytes::from(body)));
    *response.status_mut() = status;
    let headers = response.headers_mut();
    for (key, value) in [
        ("content-type",content_type), ("cache-control","no-store"),("x-content-type-options","nosniff"),
        ("referrer-policy","no-referrer"),("content-security-policy",CONTENT_SECURITY),
        ("cross-origin-resource-policy","same-origin"), ("connection","close"),
    ] {
        headers.insert(header::HeaderName::from_static(key), header::HeaderValue::from_static(value));
    }
    response
}
fn text(body: &'static str, status: StatusCode) -> Response<Full<Bytes>> {
    reply(status, "text/plain; charset=utf-8", body.into())
}
fn allowed_headers(headers: &header::HeaderMap) -> bool {
    let mut hosts = headers.get_all(header::HOST).iter();
    hosts.next().is_some_and(|v| v.as_bytes() == ADDRESS.as_bytes()) && hosts.next().is_none()
        && !headers.contains_key(header::ORIGIN) && !headers.contains_key(header::TRANSFER_ENCODING)
        && (!headers.contains_key(header::CONTENT_LENGTH) || {
            let mut lengths = headers.get_all(header::CONTENT_LENGTH).iter();
            lengths.next().is_some_and(|v| v.as_bytes() == b"0") && lengths.next().is_none()
        })
}
enum ControlSource { None, Private(PathBuf), Shared(microrunner_status_wire::projection::Projection) }
impl ControlSource {
    fn read(&self)->microrunner_status_wire::Status {
        match self {
            Self::None=>microrunner_status_wire::Status::Unavailable,
            Self::Private(path)=>microrunner_status_wire::read(path),
            Self::Shared(projection)=>projection.read(),
        }
    }
}
async fn request(req: Request<Incoming>, status_dir: Arc<ControlSource>) -> Result<Response<Full<Bytes>>, Infallible> {
    let path = req.uri().path();
    let response = if !allowed_headers(req.headers()) || req.uri().authority().is_some() || req.uri().query().is_some() {
        text("Invalid local request", StatusCode::BAD_REQUEST)
    } else if req.method() != Method::GET {
        let mut r = text("Read-only", StatusCode::METHOD_NOT_ALLOWED);
        r.headers_mut().insert(header::ALLOW, header::HeaderValue::from_static("GET"));
        r
    } else {
        let json = |body| reply(StatusCode::OK, "application/json; charset=utf-8", body);
        let file = |kind, body: &str| reply(StatusCode::OK, kind, body.into());
        match path {
            "/" => file("text/html; charset=utf-8", include_str!("rest/index.html")),
            "/console.js" => file("text/javascript; charset=utf-8", include_str!("rest/console.js")),
            "/console.css" => file("text/css; charset=utf-8", include_str!("rest/console.css")),
            "/api/v1/setup" => json(microrunner_linux::setup::snapshot(&crate::sense::collect())),
            "/api/v1/system" => json(microrunner_linux::system_snapshot(&crate::sense::collect())),
            "/api/v1/status" => json(microrunner_linux::worker_snapshot_with_control(&crate::sense::collect(), status_dir.read())),
            "/api/v1/runtime" => json(crate::runtime_snapshot(&crate::sense::collect())),
            "/api/v1/services" | "/api/v1/jobs" | "/api/v1/events" =>
                json(r#"{"availability":"not_connected","rows":[]}"#.into()),
            _ => text("Not found", StatusCode::NOT_FOUND),
        }
    };
    Ok(response)
}
pub fn serve(status_dir: Option<PathBuf>) -> io::Result<()> {
    if let Some(dir)=&status_dir {
        microrunner_status_wire::check_directory(dir)?;
        if !dir.file_name().and_then(|v|v.to_str()).is_some_and(|v|v.starts_with("lab-kamaji-debian-")){
            return Err(io::Error::other("Control status path must be an explicit Debian lab profile"));
        }
    }
    serve_source(status_dir.map_or(ControlSource::None,ControlSource::Private))
}
pub fn serve_projection(projection: microrunner_status_wire::projection::Projection) -> io::Result<()> {
    serve_source(ControlSource::Shared(projection))
}
fn serve_source(source: ControlSource) -> io::Result<()> {
    let status_dir=Arc::new(source);
    tokio::runtime::Builder::new_current_thread().enable_all().build()?.block_on(async {
        let listener = TcpListener::bind(ADDRESS).await?;
        let limit = Arc::new(Semaphore::new(8));
        eprintln!("MicroRunner local console: http://{ADDRESS}/");
        loop {
            let (socket, _) = listener.accept().await?;
            let Ok(permit) = Arc::clone(&limit).try_acquire_owned() else { drop(socket); continue };
            let state = Arc::clone(&status_dir);
            tokio::spawn(async move {
                let _permit = permit;
                let mut http = hyper::server::conn::http1::Builder::new();
                http.timer(TokioTimer::new()).header_read_timeout(Duration::from_secs(3))
                    .keep_alive(false).max_headers(32).max_buf_size(8192);
                let _ = timeout(Duration::from_secs(5), http.serve_connection(TokioIo::new(socket), service_fn(move |req| request(req,Arc::clone(&state))))).await;
            });
        }
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn refuses_foreign_duplicate_and_origin_headers() {
        let mut h = header::HeaderMap::new();
        assert!(!allowed_headers(&h));
        h.insert(header::HOST, "other.example".parse().unwrap());
        assert!(!allowed_headers(&h));
        h.insert(header::HOST, ADDRESS.parse().unwrap());
        assert!(allowed_headers(&h));
        h.append(header::HOST, ADDRESS.parse().unwrap());
        assert!(!allowed_headers(&h));
        h.remove(header::HOST);
        h.insert(header::HOST, ADDRESS.parse().unwrap());
        h.insert(header::ORIGIN, "https://other.example".parse().unwrap());
        assert!(!allowed_headers(&h));
    }
}
