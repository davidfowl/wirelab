use http11::{Request, Response, Server, ServerOptions};

fn handle(request: Request) -> Response {
    match (request.method.as_str(), request.path()) {
        ("GET" | "HEAD", "/") => Response::text(200, "Hello World!"),
        ("POST", "/echo") => {
            let mut response = Response::new(200, request.body);
            // RFC 9110 §6.5.1. Inspect trailers separately from initial headers.
            if request.trailers.iter().any(|(name, value)| name == "x-note" && value.as_slice() == b"end") {
                response.headers.push(("X-Observed-Note".to_string(), b"yes".to_vec()));
            }
            response
        }
        _ => Response::text(404, "Not found"),
    }
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap_or_else(|| "8080".to_string());
    let server = Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?;
    server.serve(handle)
}
