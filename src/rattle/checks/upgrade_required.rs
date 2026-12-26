// Host for tests/library/upgrade_required.py. Every path but /other returns a 426.
use http11::{Request, Response, ResponseBody, Server, ServerOptions};
use std::io;

fn field(name: &str, value: &str) -> (String, Vec<u8>) { (name.to_owned(), value.as_bytes().to_vec()) }

fn produce(body: &mut ResponseBody<'_>) -> io::Result<()> {
    body.write(b"a")?;
    body.write(b"bc")
}

fn reply(request: Request) -> Response {
    let path = request.path();
    let mut response = match path {
        "/other" => return Response::new(200, b"abc".to_vec()),
        "/hint" => return Response::early_hints("</a.css>", || {
            let mut last = Response::new(426, b"abc".to_vec());
            last.headers.push(field("X-Test", "planned"));
            last
        }),
        "/named" => {
            let mut response = Response::new(426, Vec::new());
            response.headers.push(field("Upgrade", "other"));
            return response;
        }
        "/stream" => Response::stream(426, None, produce),
        "/duplex" => Response::duplex(426, |duplex| { duplex.write(b"a")?; duplex.write(b"bc")?; duplex.drain() }),
        "/fixed" => Response::stream(426, Some(3), produce),
        _ => Response::new(426, b"abc".to_vec()),
    };
    if path == "/tail" { response.trailers.push(field("X-End", "yes")); }
    if let Some(count) = path.strip_prefix("/count/") {
        for _ in 0..count.parse::<usize>().unwrap() { response.headers.push(field("X-Pad", "x")); }
    } else {
        response.headers.push(field("X-Test", "planned"));
    }
    response
}

pub fn listen(port: &str, protocol: &str, mode: &str) -> io::Result<()> {
    let options = ServerOptions {
        upgrade_protocol: if protocol == "-" { None } else { Some(protocol.to_owned()) },
        ..ServerOptions::default()
    };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    if mode == "streaming" { server.serve_streaming(|request, _| reply(request)) } else { server.serve(reply) }
}
