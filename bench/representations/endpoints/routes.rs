use http11::{Endpoints, SelectedRequest, Response, Server, ServerOptions};

fn echo(mut request: SelectedRequest<'_>) -> Response {
    let Ok(values) = request.values("X-Trace") else { return Response::new(500, Vec::new()); };
    if !values.eq([&b"one"[..], &b"two"[..]]) {
        return Response::new(400, Vec::new());
    }
    let mut response = Response::new(200, std::mem::take(&mut request.body));
    if request.trailers.iter().any(|(name, value)| name == "x-note" && value.as_slice() == b"end") {
        response.headers.push(("X-Observed-Note".to_string(), b"yes".to_vec()));
    }
    response
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap();
    let mut options = ServerOptions::default();
    options.max_body_bytes = 8192;
    options.max_buffered_body_bytes = 8192;
    let endpoints = Endpoints::new().max_concurrent(4)?
        .buffered("GET", "/", &[], 0, None, |_| Response::static_text(200, "Hello World!"))?
        .buffered("POST", "/echo", &["X-Trace"], 4096, None, echo)?
        .streaming("POST", "/upload", &[], 6144, Some(1), |_, body| {
            let _ = body.drain();
            Response::new(204, Vec::new())
        })?;
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    server.serve_endpoints(&endpoints)
}
