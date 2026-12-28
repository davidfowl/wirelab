// Loopback comparison application. Each PUT creates or replaces a resource.
use http11::{Request, Response, Server, ServerOptions};
use std::collections::HashMap;
use std::sync::Arc;

// The control routes never read stored data. In particular, the benchmark
// GET /control/links must not serialize unrelated requests on the map (#322).
fn control(request: &Request) -> Option<Response> {
    Some(match request.method.as_str() {
        "GET" if request.target == "/control/tails/names" => {
            let mut res = Response::new(200, b"abc".to_vec());
            res.trailers.push(("X-Zone".to_owned(), b"west".to_vec()));
            res.trailers.push(("X-Note".to_owned(), b"red, blue".to_vec()));
            res.trailers.push(("x-zone".to_owned(), b"east".to_vec()));
            res
        }
        "GET" if request.target == "/control/tails/body" || request.target == "/control/tails/empty" => {
            let data = if request.target.ends_with("/body") { b"abc".to_vec() } else { Vec::new() };
            let mut res = Response::new(200, data);
            res.headers.push(("X-Note".to_owned(), b"start".to_vec()));
            res.trailers.push(("X-Note".to_owned(), b"end".to_vec()));
            res
        }
        "GET" | "HEAD" if request.target == "/control/links" => {
            let mut res = Response::new(200, b"abc".to_vec());
            res.headers.push(("X-Label".to_owned(), b"  red:blue  ".to_vec()));
            res.headers.push(("Link".to_owned(), b"</a>; rel=first; title=\"a,b\"".to_vec()));
            res.headers.push(("Link".to_owned(), b"</b>; rel=last; title=\"c:d\"".to_vec()));
            res
        }
        "GET" if request.target == "/control/reset" => Response::new(205, Vec::new()),
        _ => return None,
    })
}

fn stored(items: &mut HashMap<String, Arc<Vec<u8>>>, request: Request) -> Response {
    match request.method.as_str() {
        "PUT" => {
            let observed = request.trailers.iter()
                .any(|(name, value)| name == "x-note" && value.as_slice() == b"end");
            let old = items.insert(request.target, Arc::new(request.body));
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
            Some(data) => Response::shared(200, data.clone()),
            None => Response::new(404, Vec::new()),
        },
        _ => Response::new(501, Vec::new()),
    }
}

fn in_file(path: &str) -> std::io::Result<Response> {
    let file = std::fs::File::open(path)?;
    let length = file.metadata()?.len() as usize;
    Ok(Response::file(200, file, 0, length))
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).expect("port");
    let mut options = ServerOptions::default();
    // The connection benchmark sets the workers and the connection limit.
    if let Some(workers) = std::env::args().nth(2) { options.workers = workers.parse().expect("workers"); }
    options.max_connections = options.max_connections.max(options.workers);
    if let Some(limit) = std::env::args().nth(3) { options.max_connections = limit.parse().expect("connections"); }
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    // With a file, every reply is that file, opened for each GET as nginx does.
    if let Some(path) = std::env::args().nth(4) {
        return server.serve(move |_| in_file(&path).unwrap_or_else(|_| Response::new(500, Vec::new())));
    }
    let items = std::sync::Mutex::new(HashMap::new());
    server.serve(|request| match control(&request) {
        Some(response) => response,
        None => stored(&mut items.lock().unwrap(), request),
    })
}
