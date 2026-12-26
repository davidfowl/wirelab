use http11::{BorrowedRequest, Endpoints, Response, Server, ServerOptions};

fn echo(request: BorrowedRequest<'_>, observe: bool) -> Response {
    let observed = observe && request.trailers.iter()
        .any(|(name, value)| name == "x-note" && value.as_slice() == b"end");
    let mut response = Response::new(200, request.into_body());
    if observed {
        response.headers.push(("X-Observed-Note".to_string(), b"yes".to_vec()));
    }
    response
}

fn by_query(request: BorrowedRequest<'_>) -> Response {
    let observe = request.raw_query() == Some("note=yes");
    echo(request, observe)
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap();
    let mut options = ServerOptions::default();
    options.max_body_bytes = 8192;
    options.max_buffered_body_bytes = 8192;
    let endpoints = Endpoints::new().max_concurrent(4)?
        .fixed_text("GET", "/", "Hello World!", 0, None)?
        .repeated("POST", "/echo", "X-Trace", 4096, None, |request, values| {
            if values.len() != 2 || values[0] != b"one" || values[1] != b"two" {
                return Response::new(400, Vec::new());
            }
            echo(request, true)
        })?
        .required("POST", "/single", "X-Trace", 4096, None, |request, _| by_query(request))?
        .optional("POST", "/optional", "X-Trace", 4096, None, |request, _| by_query(request))?
        .streaming("POST", "/upload", &[], 6144, Some(1), |_, body| {
            let _ = body.drain();
            Response::new(204, Vec::new())
        })?;
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    server.serve_endpoints(&endpoints)
}
