mod pipeline;
mod pressure;
mod proxy;
mod request_body;
mod async_pool;
mod client_pool;
mod hosts;
mod large;
mod connect;
mod tasks;
mod body_budget;
mod source;
mod server_handoff;
mod window;
mod handoff;
mod handshake;
mod eof;
mod hints;
mod duplex;
mod receive;
mod shared;
mod shutdown;
mod outcomes;
mod upgrade_required;
use http11::{Request, Response, Server, ServerOptions};
use std::sync::{Arc, Condvar, Mutex};

// Test-only gate. The observer releases each paused producer on a separate
// connection and terminates the process if the listener cannot make progress.
struct Gate {
    open: Mutex<bool>,
    changed: Condvar,
}

fn handle(request: Request, gate: &Arc<Gate>) -> Response {
    let mut response = Response::new(200, Vec::new());
    let (name, value) = match request.path() {
        path if path.starts_with("/tails/") => {
            response.status = path[7..].parse().unwrap_or(0);
            for (name, value) in &request.headers {
                let v = std::str::from_utf8(value).unwrap_or("");
                let n = v.parse::<usize>().unwrap_or(0);
                match name.as_str() {
                    "x-body" if n <= 65536 => response.body = vec![b'b'; n],
                    "x-headers" if n <= 101 => {
                        for _ in 0..n { response.headers.push(("X-Pad".to_owned(), b"x".to_vec())); }
                    }
                    "x-tails" if n <= 101 => {
                        for _ in 0..n { response.trailers.push(("X-Pad".to_owned(), b"x".to_vec())); }
                    }
                    "x-width" if n <= 8193 => response.trailers.push(("X-Pad".to_owned(), vec![b'x'; n])),
                    "x-long" if n <= 8193 => response.trailers.push((format!("X-{}", "n".repeat(n)), Vec::new())),
                    "x-char" if n <= 255 => {
                        let key = format!("X-A{}B", char::from(n as u8));
                        response.trailers.push((key, b"end".to_vec()));
                    }
                    "x-invalid" => response.trailers.push(("X-Note".to_owned(), b"a\r\nb".to_vec())),
                    "x-field" => response.trailers.push((v.to_owned(), b"end".to_vec())),
                    _ => {}
                }
            }
            return response;
        }
        // /inject/n/0d puts byte 0x0d into a field name, /inject/v/0d into a value.
        path if path.starts_with("/inject/") && path.len() == 12 => {
            let byte = u8::from_str_radix(&path[10..], 16).unwrap_or(b'?');
            if path.as_bytes()[8] == b'n' {
                response.headers.push((format!("X-In{}ject", byte as char), b"x".to_vec()));
            } else {
                response.headers.push(("X-Injected".to_owned(), vec![b'a', byte, b'b']));
            }
            return response;
        }
        path if path.starts_with("/name/") => (&path[6..], "x"),
        path if path.starts_with("/pair/") && path.len() == 15 => {
            let n = path[6..10].parse::<usize>().unwrap_or(0).min(8193);
            let v = path[11..].parse::<usize>().unwrap_or(0).min(8193);
            response.headers.push(("N".repeat(n), vec![b'v'; v]));
            return response;
        }
        path if path.starts_with("/budget/") => {
            response.status = path[8..].parse().unwrap_or(0);
            if response.status == 200 { response.body.extend_from_slice(b"0123456789"); }
            for (name, value) in &request.headers {
                let n = std::str::from_utf8(value).ok().and_then(|s| s.parse::<usize>().ok()).unwrap_or(0);
                match name.as_str() {
                    "x-count" if n <= 101 => {
                        for _ in 0..n { response.headers.push(("X-Pad".to_owned(), vec![b'x'])); }
                    }
                    "x-pad" if n <= 8193 => response.headers.push(("X-Pad".to_owned(), vec![b'x'; n])),
                    _ => {}
                }
            }
            return response;
        }
        "/stream" | "/stream/fixed" | "/stream/fail" | "/stream/short" | "/stream/over"
        | "/stream/tail" | "/stream/tail-short" | "/stream/empty" => {
            let trailers = request.path().starts_with("/stream/tail");
            let length = match request.path() {
                "/stream/fixed" | "/stream/short" | "/stream/tail" | "/stream/tail-short" => Some(3),
                "/stream/over" => Some(2),
                _ => None,
            };
            let mut response = Response::stream(200, length, move |body| {
                if request.path() == "/stream/empty" { return body.write(b""); }
                body.write(b"a")?;
                body.write(b"")?;
                match request.path() {
                    "/stream/fail" => Err(std::io::ErrorKind::Other.into()),
                    "/stream/short" | "/stream/tail-short" => Ok(()),
                    "/stream/over" => {
                        let _ = body.write(b"bc");
                        let _ = body.write(b"b");
                        Ok(())
                    }
                    _ => body.write(b"\r\n"),
                }
            });
            if trailers { response.trailers.push(("X-End".to_owned(), b"yes".to_vec())); }
            return response;
        }
        "/hold" | "/hold-fail" if request.body.len() == 3 => {
            let gate = gate.clone();
            return Response::stream(200, Some(3), move |body| {
                body.write(&request.body[..1])?;
                // No store or transport lock spans the application wait.
                {
                    let mut open = gate.changed.wait_while(gate.open.lock().unwrap(), |v| !*v).unwrap();
                    *open = false;
                }
                if request.path() == "/hold-fail" { return Err(std::io::ErrorKind::Other.into()); }
                body.write(&request.body[1..])
            });
        }
        "/release" => {
            *gate.open.lock().unwrap() = true;
            gate.changed.notify_one();
            return response;
        }
        "/length" => ("CoNtEnT-LeNgTh", "3"),
        "/coding" => ("Transfer-Encoding", "chunked"),
        "/newline" => ("X-Test", "a\r\nb"),
        "/reset" => return Response::new(205, Vec::new()),
        // What the handler was given (#134).
        "/authority" => return Response::new(200, request.authority.into_bytes()),
        "/host" => {
            let seen: Vec<&[u8]> = request.headers.iter().filter(|(name, _)| name == "host").map(|(_, value)| &value[..]).collect();
            return Response::new(200, seen.join(&b","[..]));
        }
        "/ok" => {
            response.body = request.body;
            ("X-Test", "yes")
        }
        path => {
            let empty = path.starts_with("/empty/");
            let number = if empty { &path[7..] } else { &path[1..] };
            response.status = number.parse().unwrap_or(0);
            if !empty { response.body.extend_from_slice(b"abc"); }
            ("X-Test", "planned")
        }
    };
    response.headers.push((name.to_owned(), value.as_bytes().to_vec()));
    response
}

// A handler that reads its own upload keeps its worker until the last byte.
// tests/library/quiet_connections.py holds workers with it.
fn occupied(port: &str, connections: Option<String>) -> std::io::Result<()> {
    let mut options = ServerOptions::default();
    if let Some(limit) = connections { options.max_connections = limit.parse().unwrap(); }
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve_streaming(|request, input| {
        if request.path() == "/" { return Response::static_text(200, "Hello World!"); }
        let mut body = Vec::new();
        match std::io::Read::read_to_end(input, &mut body) {
            Ok(_) => Response::new(200, body),
            Err(_) => Response::new(400, Vec::new()),
        }
    })
}

fn main() -> std::io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().unwrap();
    if port == "--upgrade-required" {
        return upgrade_required::listen(&args.next().unwrap(), &args.next().unwrap(), &args.next().unwrap());
    }
    if port == "--upload-upgrade" { return server_handoff::uploads(); }
    if port == "--upload-upgrade-tcp" { return server_handoff::upload_tcp(&args.next().unwrap()); }
    if port == "--server-write-budget" { return server_handoff::write_budget(); }
    if port == "--server-handoff" {
        return match args.next() {
            Some(port) => server_handoff::listen(&port),
            None => server_handoff::run(),
        };
    }
    if port == "--tunnel" || port == "--tunnel-compat" {
        let proxy = args.next().ok_or(std::io::ErrorKind::InvalidInput)?;
        let destination = args.next().ok_or(std::io::ErrorKind::InvalidInput)?;
        return handoff::tunnel(&proxy, &destination, port == "--tunnel-compat");
    }
    if port == "--switch-failure" { return handoff::retirement(); }
    if port == "--handshake" { return handshake::run(&args.collect::<Vec<_>>()); }
    if port == "--proxied" { return handshake::proxied(&args.collect::<Vec<_>>()); }
    if port == "--handoff" {
        return match args.next() {
            Some(kind) => handoff::echo(&kind, &args.next().unwrap()),
            None => handoff::run(),
        };
    }
    if port == "--pipeline-pressure" { return pipeline::pressure(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--reuse" { return pipeline::reuse(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--hold" { return pipeline::hold(&args.next().unwrap(), &args.next().unwrap(), &args.next().unwrap()); }
    if port == "--large" { return large::run(false, args.collect()); }
    if port == "--async" {
        let kind = args.next();
        if kind.as_deref() == Some("--large") { return large::run(true, args.collect()); }
        if kind.as_deref() == Some("--connect") { return connect::run(true, args.collect()); }
        if kind.as_deref() == Some("--hosts") { return hosts::run_async(args.collect()); }
        return async_pool::run(&args.next().unwrap(), args.collect());
    }
    if port == "--connect" { return connect::run(false, args.collect()); }
    if port == "--proxy" { return proxy::run(args.collect()); }
    if port == "--hosts" { return hosts::run(args.collect()); }
    if port == "--pool" { return client_pool::run(&args.next().unwrap(), args.collect()); }
    if port == "--fields" { return pipeline::fields(&args.next().unwrap()); }
    if port == "--close" { return pipeline::close(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--pipeline-write" { return pipeline::writes(); }
    if port == "--forward" {
        return pipeline::forward(&args.next().unwrap(), &args.next().unwrap(), &args.next().unwrap(),
                                 &args.next().unwrap(), &args.next().unwrap());
    }
    if port == "--pipeline" { return pipeline::observe(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--request-body" { return request_body::serve(&args.next().unwrap()); }
    if port == "--pressure" { return pressure::run(&args.next().unwrap()); }
    if port == "--body-budget" { return body_budget::run(args.collect()); }
    if port == "--mixed-stop" { return outcomes::mixed_stop(args.collect()); }
    if port == "--outcomes" || port == "--outcomes-buffered" {
        return outcomes::run(args.collect(), port == "--outcomes-buffered");
    }
    if port == "--upload-echo" { return source::echo(&args.next().unwrap()); }
    if port == "--interim" { return source::interim(args.collect()); }
    if port == "--upload-trailers" { return source::trailers(args.collect()); }
    if port == "--source" { return source::observe(args.collect()); }
    if port == "--download" { return window::run(true); }
    if port == "--window" { return window::run(false); }
    if port == "--early-hints" { return hints::run(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--duplex" { return duplex::run(&args.next().unwrap(), &args.next().unwrap()); }
    if port == "--eof" {
        return eof::run(&args.next().unwrap(), &args.next().unwrap(), args.next().unwrap().parse().unwrap());
    }
    if port == "--startup" {
        return shutdown::startup(&args.next().unwrap(), &args.next().unwrap());
    }
    if port == "--shutdown" {
        return shutdown::run(&args.next().unwrap(), args.next().unwrap().parse().unwrap(),
            args.next().map(|arg| arg.parse().unwrap()));
    }
    if port == "--receive" { return receive::listen(&args.next().unwrap()); }
    if port == "--receive-owned" { return receive::accept(&args.next().unwrap()); }
    if port == "--shared" { return shared::listen(&args.next().unwrap()); }
    if port == "--occupied" { return occupied(&args.next().unwrap(), args.next()); }
    let options = ServerOptions { max_requests: 2, max_body_bytes: 3, max_buffered_body_bytes: 4, ..ServerOptions::default() };
    let gate = Arc::new(Gate { open: Mutex::new(false), changed: Condvar::new() });
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(|request| handle(request, &gate))
}
