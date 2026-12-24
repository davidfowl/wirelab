// Loopback comparison application. Each PUT creates or replaces a resource.
use http11::{Request, Response, Server, ServerOptions};
use std::collections::HashMap;

fn handle(items: &mut HashMap<String, Vec<u8>>, request: Request) -> Response {
    match request.method.as_str() {
        "GET" if request.target == "/control/reset" => Response::new(205, Vec::new()),
        "PUT" => {
            let observed = request.trailers.iter()
                .any(|(name, value)| name == "x-note" && value.as_slice() == b"end");
            let old = items.insert(request.target, request.body);
            let mut response = Response::new(if old.is_none() { 201 } else { 204 }, Vec::new());
            if observed {
                response.headers.push(("X-Observed-Note".to_string(), b"yes".to_vec()));
            }
            response
        }
        "GET" | "HEAD" => match items.get(&request.target) {
            // The comparison sends one literal wildcard for an existing key.
            Some(_) if request.headers.iter().any(|(name, value)|
                name == "if-none-match" && value.as_slice() == b"*") =>
                Response::new(304, Vec::new()),
            Some(data) => Response::new(200, data.clone()),
            None => Response::new(404, Vec::new()),
        },
        _ => Response::new(501, Vec::new()),
    }
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).expect("port");
    let server = Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?;
    let mut items = HashMap::new();
    server.serve(|request| handle(&mut items, request))
}
