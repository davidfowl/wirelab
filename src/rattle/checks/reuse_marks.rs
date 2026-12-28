//! The public handler returns the target and authority of this request.
//! tests/framing/reuse checks each pair in reply order on the same socket.
use http11::{Request, Response, Server, ServerOptions};
use std::io;

fn handle(request: Request) -> Response {
    let body = format!("{} {}", request.target, request.authority);
    Response::new(200, body.into_bytes())
}

fn main() -> io::Result<()> {
    let port = std::env::args().nth(1).and_then(|s| s.parse::<u16>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?.serve(handle)
}
