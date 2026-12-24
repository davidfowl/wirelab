use http11::{Request, Response, Server, ServerOptions};

fn handle(request: Request) -> Response {
    match (request.method.as_str(), request.path()) {
        ("GET" | "HEAD", "/") => Response::text(200, "Hello World!"),
        ("POST", "/echo") => Response::new(200, request.body),
        _ => Response::text(404, "Not found"),
    }
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap_or_else(|| "8080".to_string());
    let server = Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?;
    server.serve(handle)
}
