// Test-only host for tests/library/early_hints.py and tests/server/hints/run.py.
// It takes the same modes as tests/server/hints/blood/main.blood, serves one
// connection and then prints callbacks, flushes and the outcome totals.
use http11::{ExchangeOutcome, Request, Response, ServerMetrics, ServerOptions, ServerProtocol,
    ServerTransport, TimedRead};
use std::io::{self, BufRead, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

const STYLE: &str = "</style.css>; rel=preload; as=style";
const SCRIPT: &str = "</app.js>; rel=preload; as=script";
const LATE_MS: u64 = 400;

struct State {
    mode: String,
    flushes: AtomicUsize,
    callbacks: AtomicUsize,
}

// Count each flush the server asks for. In flush mode every one fails, so
// the peer can hold a complete 103 that the server must treat as unsent.
struct Counted {
    stream: TcpStream,
    state: Arc<State>,
}

impl Read for Counted {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.stream.read(bytes) }
}

impl TimedRead for Counted {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { TimedRead::read_timeout(&self.stream, timeout) }
}

impl Write for Counted {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.stream.write(bytes) }

    fn flush(&mut self) -> io::Result<()> {
        self.state.flushes.fetch_add(1, Ordering::SeqCst);
        if self.state.mode == "flush" { return Err(io::ErrorKind::Other.into()); }
        self.stream.flush()
    }
}

impl ServerTransport for Counted {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> { ServerTransport::write_timeout(&self.stream, timeout) }
}

fn link(value: &str) -> (String, Vec<u8>) { ("Link".to_owned(), value.as_bytes().to_vec()) }

fn padded(size: usize) -> (String, Vec<u8>) { ("Link".to_owned(), vec![b'x'; size]) }

// The step after the hint numbered `sent`. The peer releases each step of a
// normal exchange only after it has read the complete 103.
fn after(state: Arc<State>, grants: usize, sent: usize, finish: Response) -> Response {
    let mode = state.mode.clone();
    // The server never sends a 100 or 103 to HTTP/1.0, so no flush precedes the step.
    let flushed = if mode == "legacy" { 0 } else { grants + sent };
    assert_eq!(state.flushes.load(Ordering::SeqCst), flushed);
    assert_eq!(state.callbacks.fetch_add(1, Ordering::SeqCst) + 1, sent);
    if mode == "normal" {
        let mut line = String::new();
        io::stdin().lock().read_line(&mut line).unwrap();
        assert_eq!(line, if sent == 1 { "next\n" } else { "finish\n" });
    }
    // The Blood host declines here. A status no reply can have does the same.
    if matches!(mode.as_str(), "callback" | "count" | "section") { return Response::new(99, Vec::new()); }
    if sent == 1 {
        return Response::early_hints(SCRIPT, move || after(state, grants, 2, finish));
    }
    finish
}

fn two_hints(state: &Arc<State>, grants: usize, finish: Response) -> Response {
    let state = state.clone();
    Response::early_hints(STYLE, move || after(state, grants, 1, finish))
}

fn handle(state: &Arc<State>, request: Request) -> Response {
    let mode = state.mode.as_str();
    if request.path() == "/next" {
        // A fresh request has its own allowance of hints.
        if mode == "reuse" {
            let base = state.callbacks.load(Ordering::SeqCst);
            assert_eq!(base, 2);
            let counted = state.clone();
            return Response::early_hints(STYLE, move || {
                counted.callbacks.fetch_add(1, Ordering::SeqCst);
                Response::early_hints(SCRIPT, move || {
                    counted.callbacks.fetch_add(1, Ordering::SeqCst);
                    Response::new(204, Vec::new())
                })
            });
        }
        assert!(matches!(mode, "normal" | "legacy") && state.callbacks.load(Ordering::SeqCst) == 2);
        return Response::new(204, Vec::new());
    }
    assert_eq!(request.path(), "/hints");
    let post = request.method == "POST";
    if post { assert_eq!(request.body, b"abc"); }
    let grants = post as usize;
    let hello = Response::new(200, b"hello".to_vec());
    let mut response = two_hints(state, grants, hello);
    match mode {
        "late" => {
            // Each wait fits the write budget. Together they pass it.
            let counted = state.clone();
            return Response::early_hints(STYLE, move || {
                counted.callbacks.fetch_add(1, Ordering::SeqCst);
                std::thread::sleep(Duration::from_millis(LATE_MS));
                Response::stream(200, Some(1), |body| {
                    std::thread::sleep(Duration::from_millis(LATE_MS));
                    body.write(b"x")
                })
            });
        }
        "plain" => return Response::new(103, Vec::new()),
        "count" | "extra" => {
            response.headers.clear();
            for i in 0..if mode == "count" { 100 } else { 101 } { response.headers.push(link(&format!("</{i}>"))); }
        }
        "section" | "overflow" => {
            // Seven 8192-byte field lines and a last line to the section limit.
            response.headers.clear();
            for _ in 0..7 { response.headers.push(padded(8186)); }
            response.headers.push(padded(if mode == "section" { 8142 } else { 8143 }));
        }
        "wide" => response.headers[0] = padded(8187),
        // The whole section is checked, even a bad second Link.
        "invalid" => response.headers.push(link("bad\r\n")),
        "blank" => response.headers.push(link(" \t ")),
        "framing" => response.headers.push(("Content-Length".to_owned(), b"0".to_vec())),
        "connection" => response.headers.push(("Connection".to_owned(), b"close".to_vec())),
        "body" => response.body.extend_from_slice(b"oops"),
        "trailer" => response.trailers.push(("X-End".to_owned(), b"x".to_vec())),
        _ => {}
    }
    response
}

pub fn run(mode: &str, limit: &str) -> io::Result<()> {
    if mode == "options" {
        for bad in [0, 17] {
            assert!(ServerProtocol::new(ServerOptions { max_interim: bad, ..ServerOptions::default() }).is_err());
        }
        ServerProtocol::new(ServerOptions { max_interim: 16, ..ServerOptions::default() })?;
        assert_eq!(ServerOptions::default().max_interim, 16);
        return Ok(());
    }
    let metrics = Arc::new(ServerMetrics::new());
    let options = ServerOptions {
        max_interim: limit.parse().map_err(|_| io::ErrorKind::InvalidInput)?,
        observer: Some(metrics.clone()),
        write_timeout: Duration::from_millis(if mode == "late" { LATE_MS * 3 / 2 } else { 30_000 }),
        ..ServerOptions::default()
    };
    let server = ServerProtocol::new(options)?;
    let listener = TcpListener::bind("127.0.0.1:0")?;
    println!("{}", listener.local_addr()?.port());
    let (stream, _) = listener.accept()?;
    stream.set_nodelay(true)?;
    let mut peer = stream.try_clone()?;
    let state = Arc::new(State { mode: mode.to_owned(), flushes: AtomicUsize::new(0), callbacks: AtomicUsize::new(0) });
    let served = server.serve_transport(Counted { stream, state: state.clone() }, |request| handle(&state, request));
    assert_eq!(served.is_none(), mode == "flush" || mode == "late");
    // Let the peer read a closing reply before unread input can reset it.
    let _ = peer.shutdown(Shutdown::Write);
    peer.set_read_timeout(Some(Duration::from_secs(2)))?;
    let mut rest = [0u8; 512];
    while matches!(peer.read(&mut rest), Ok(n) if n != 0) {}
    println!("{} {} {} {} {}", state.callbacks.load(Ordering::SeqCst), state.flushes.load(Ordering::SeqCst),
        metrics.count(ExchangeOutcome::Completed), metrics.count(ExchangeOutcome::ApplicationFailed),
        metrics.count(ExchangeOutcome::TransportFailed));
    Ok(())
}
