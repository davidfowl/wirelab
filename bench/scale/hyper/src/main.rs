//! Loopback comparison for the scale drivers. Hyper owns HTTP/1.1 framing.
#![forbid(unsafe_code)]

use http_body_util::{BodyExt, Full, LengthLimitError, Limited};
use hyper::body::{Bytes, Incoming};
use hyper::{Method, Request, Response, StatusCode, server::conn::http1, service::service_fn};
use hyper_util::rt::TokioIo;
use std::collections::HashMap;
use std::convert::Infallible;
use std::net::Ipv4Addr;
use std::sync::{Arc, RwLock};
use tokio::net::TcpListener;

const MAX_BODY: usize = 16 << 20;
type Store = Arc<RwLock<HashMap<String, Bytes>>>;

async fn handle(req: Request<Incoming>, store: Store) -> Result<Response<Full<Bytes>>, Infallible> {
    let (parts, body) = req.into_parts();
    let key = parts.uri.path();
    let status = match parts.method {
        Method::GET => {
            if let Some(data) = store.read().unwrap().get(key).cloned() {
                return Ok(Response::new(Full::new(data)));
            }
            StatusCode::NOT_FOUND
        }
        Method::PUT => match Limited::new(body, MAX_BODY).collect().await {
            Ok(data) => {
                let data = data.to_bytes();
                let prior = store.write().unwrap().insert(key.to_owned(), data);
                if prior.is_some() {
                    StatusCode::NO_CONTENT
                } else {
                    StatusCode::CREATED
                }
            }
            Err(err) if err.is::<LengthLimitError>() => StatusCode::PAYLOAD_TOO_LARGE,
            Err(_) => StatusCode::BAD_REQUEST,
        },
        _ => StatusCode::METHOD_NOT_ALLOWED,
    };
    let mut response = Response::new(Full::new(Bytes::new()));
    *response.status_mut() = status;
    Ok(response)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    let [_, port] = args.as_slice() else {
        return Err("usage: hyper-store PORT".into());
    };
    let port: u16 = port.parse()?;
    let runtime = tokio::runtime::Builder::new_multi_thread()
        .enable_io()
        .build()?;
    runtime.block_on(async {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, port)).await?;
        let store = Store::default();
        loop {
            let (socket, _) = listener.accept().await?;
            socket.set_nodelay(true)?;
            let store = Arc::clone(&store);
            tokio::spawn(async move {
                let service = service_fn(move |req| handle(req, Arc::clone(&store)));
                let _ = http1::Builder::new()
                    .serve_connection(TokioIo::new(socket), service)
                    .await;
            });
        }
    })
}
