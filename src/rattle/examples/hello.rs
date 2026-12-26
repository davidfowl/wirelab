use http11::{HeaderSelection, SelectedRequest, Response, Server, ServerOptions};

fn handle(mut request: SelectedRequest<'_>) -> Response {
    match (request.method.as_str(), request.path()) {
        ("GET" | "HEAD", "/") => Response::static_text(200, "Hello World!"),
        ("POST", "/echo") => {
            let mut response = Response::new(200, std::mem::take(&mut request.body));
            // RFC 9110 §6.5.1. Inspect trailers separately from initial headers.
            if request.trailers.iter().any(|(name, value)| name == "x-note" && value.as_slice() == b"end") {
                response.headers.push(("X-Observed-Note".to_string(), b"yes".to_vec()));
            }
            response
        }
        _ => Response::static_text(404, "Not found"),
    }
}

fn main() -> std::io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().unwrap_or_else(|| "8080".to_string());
    let mut options = ServerOptions::default();
    if let Some(limit) = args.next() {
        options.max_connections_per_address = limit.parse()
            .map_err(|_| std::io::Error::new(std::io::ErrorKind::InvalidInput, "expected an address limit"))?;
    }
    // The tests fill the listener with as many connections as workers.
    if let Some(limit) = args.next() {
        options.max_connections = limit.parse()
            .map_err(|_| std::io::Error::new(std::io::ErrorKind::InvalidInput, "expected a connection limit"))?;
    }
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    server.serve_selected(&HeaderSelection::none(), handle)
}
