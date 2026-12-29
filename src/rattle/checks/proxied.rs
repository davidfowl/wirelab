//! The Rattle origin behind the proxies in comparison/proxies (#79).
//! Port, then how long a connection may wait for its next request in ms.
//! Records each request the handler gets. GET /log returns and clears it.
//! "own" says that the request lacks the field every proxy here adds.
//! Our own proxies add an address that no client has.
use http11::{Request, Response, Server, ServerOptions};
use std::io;
use std::sync::Mutex;
use std::time::Duration;

fn handle(request: Request, log: &Mutex<Vec<u8>>) -> Response {
    let path = request.path();
    let mut log = log.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if path == "/log" { return Response::new(200, std::mem::take(&mut *log)); }

    let mut sum = 0u32;
    for &byte in &request.body { sum = sum.wrapping_mul(31).wrapping_add(u32::from(byte)); }
    let mut line = format!("{} {} {} {sum} ", request.method, request.target, request.body.len()).into_bytes();
    let note = request.trailers.iter().find(|(name, _)| name.eq_ignore_ascii_case("x-note"));
    line.extend_from_slice(note.map_or(b"-", |(_, value)| value.as_slice()));
    let marks = request.headers.iter().filter(|(name, value)| name.eq_ignore_ascii_case("x-proxied")
        || name.eq_ignore_ascii_case("x-forwarded-for") && value.as_slice() == b"192.0.2.7").count();
    log.extend_from_slice(&line);
    log.extend_from_slice(if marks == 1 { b" proxied\n" } else { b" own\n" });
    drop(log);

    match path {
        "/none" => Response::new(204, Vec::new()),
        "/large" => Response::new(200, vec![b'l'; 300_000]),
        "/stream" | "/fail" | "/fail-length" => {
            // The last two stop after 30,000 of 300,000 bytes.
            let fails = path != "/stream";
            let length = if path == "/fail-length" { Some(300_000) } else { None };
            Response::stream(200, length, move |body| {
                let block = vec![b's'; 10_000];
                for turn in 0..30 {
                    if fails && turn == 3 { return Err(io::ErrorKind::Other.into()); }
                    body.write(&block)?;
                }
                Ok(())
            })
        }
        _ => Response::new(200, line),
    }
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().and_then(|s| s.parse::<u16>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    let wait = match args.next() {
        Some(text) => text.parse().map_err(|_| io::ErrorKind::InvalidInput)?,
        None => 10_000,
    };
    let options = ServerOptions {
        workers: 64, max_connections: 64, max_body_bytes: 1 << 20,
        header_timeout: Duration::from_millis(wait), ..ServerOptions::default()
    };
    let log = Mutex::new(Vec::new());
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(|request| handle(request, &log))
}
