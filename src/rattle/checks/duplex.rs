// Test-only host for tests/library/duplex.py. The C# host in
// tests/library/csharp/DuplexHost.cs and the Blood host in
// tests/library/blood/duplex.blood serve the same routes. Only this host
// has the modes "hosted", "stop" and "expire".
use http11::{Duplex, ExchangeOutcome, Request, RequestBody, Response, Server, ServerMetrics, ServerOptions,
    ServerProtocol, ServerTransport, ShutdownResult, TimedRead};
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpListener, TcpStream};
use std::sync::Arc;
use std::time::Duration;

const SHORT_MS: u64 = 600;

// Send each part of the upload back as it arrives, then the number of
// request trailers. After a failed read a write must be refused.
fn echo(duplex: &mut Duplex<'_>, first: &[u8]) -> io::Result<()> {
    duplex.write(first)?;
    let mut block = [0u8; 4096];
    loop {
        match duplex.read(&mut block) {
            Ok(0) => break,
            Ok(count) => duplex.write(&block[..count])?,
            Err(_) => {
                assert!(duplex.write(b"late").is_err());
                return Ok(());
            }
        }
    }
    assert!(duplex.is_complete());
    let count = duplex.trailers().map_or(0, |fields| fields.len());
    duplex.write(format!("end:{count}").as_bytes())
}

// How the earlier exchanges ended. This request is not counted yet.
fn outcomes(metrics: &ServerMetrics) -> Response {
    let counts = [ExchangeOutcome::Completed, ExchangeOutcome::Rejected, ExchangeOutcome::ApplicationFailed,
        ExchangeOutcome::TransportFailed, ExchangeOutcome::BodyTimeout, ExchangeOutcome::ResponseTimeout]
        .map(|outcome| metrics.count(outcome).to_string());
    Response::new(200, counts.join(" ").into_bytes())
}

fn handle<T: ServerTransport>(request: Request, body: &mut RequestBody<'_, T>, metrics: &ServerMetrics) -> Response {
    let path = request.path().to_owned();
    if path == "/next" { return Response::new(204, Vec::new()); }
    if path == "/outcomes" { return outcomes(metrics); }
    let mut first = Vec::new();
    if path == "/first" {
        // The producer resumes after this byte, with the same length.
        let mut byte = [0u8; 1];
        if !matches!(body.read(&mut byte), Ok(1)) { return Response::new(400, Vec::new()); }
        first.push(byte[0]);
    }
    if path == "/take" {
        // One second of upload time is earned before the transfer (#101).
        let mut taken = vec![0u8; 65_536];
        if body.read_exact(&mut taken).is_err() { return Response::new(400, Vec::new()); }
    }
    let length = body.content_length();
    let status = match path.as_str() { "/status" => 204, "/reset" => 205, "/unchanged" => 304, _ => 200 };
    let mut response = Response::duplex(status, move |duplex| {
        assert_eq!(duplex.content_length(), length);
        match path.as_str() {
            "/early" => {
                // Stop after one byte. The rest of the upload stays unread.
                let mut byte = [0u8; 1];
                duplex.read_exact(&mut byte)?;
                duplex.write(&byte)
            }
            "/fail" => {
                duplex.drain()?;
                duplex.write(b"a")?;
                Err(io::ErrorKind::Other.into())
            }
            "/ahead" => {
                // The peer holds its upload back until this arrives.
                duplex.write(b"a")?;
                duplex.drain()?;
                duplex.write(b"b")
            }
            _ => echo(duplex, &first),
        }
    });
    response.trailers.push(("X-Complete".to_owned(), b"yes".to_vec()));
    if request.path() == "/hint" {
        return Response::early_hints("</style.css>; rel=preload; as=style", move || response);
    }
    response
}

// A transport that sends nothing before a flush. A peer that waits for a
// record sees a missing flush here. A plain TCP socket would hide it.
struct Held {
    stream: TcpStream,
    pending: Vec<u8>,
}

impl Read for Held {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.stream.read(bytes) }
}

impl TimedRead for Held {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { TimedRead::read_timeout(&self.stream, timeout) }
}

impl Write for Held {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.pending.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        self.stream.write_all(&self.pending)?;
        self.pending.clear();
        self.stream.flush()
    }
}

impl ServerTransport for Held {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> { ServerTransport::write_timeout(&self.stream, timeout) }
}

fn hosted(port: &str, options: ServerOptions, metrics: &ServerMetrics) -> io::Result<()> {
    let listener = TcpListener::bind(&format!("127.0.0.1:{port}"))?;
    let server = ServerProtocol::new(options)?;
    println!("ready");
    std::thread::scope(|scope| loop {
        let (stream, _) = listener.accept()?;
        let server = &server;
        scope.spawn(move || {
            let mut peer = stream.try_clone().unwrap();
            let _ = server.serve_transport_streaming(Held { stream, pending: Vec::new() },
                |request, body| handle(request, body, metrics));
            // Let the peer read a closing reply before unread input can reset it.
            let _ = peer.shutdown(Shutdown::Write);
            let _ = peer.set_read_timeout(Some(Duration::from_secs(2)));
            let mut rest = [0u8; 4096];
            while matches!(peer.read(&mut rest), Ok(n) if n != 0) {}
        });
    })
}

// A request for /stop begins the graceful stop. The process then ends by
// itself, and fails if the stop or the duplex exchange ended another way.
fn stopping(server: Server, metrics: &ServerMetrics, expire: bool) -> io::Result<()> {
    let server = server.graceful(if expire { Duration::from_millis(SHORT_MS) } else { Duration::from_secs(20) })?;
    let control = server.shutdown_handle();
    println!("ready");
    let result = server.serve_streaming(|request, body| {
        if request.path() == "/stop" { control.stop().unwrap(); }
        handle(request, body, metrics)
    })?;
    assert_eq!(result, if expire { ShutdownResult::TimedOut } else { ShutdownResult::Drained });
    // The /stop request is a duplex echo of nothing and is complete too.
    let counts = [ExchangeOutcome::Completed, ExchangeOutcome::Cancelled].map(|outcome| metrics.count(outcome));
    assert_eq!(counts, if expire { [1, 1] } else { [2, 0] });
    Ok(())
}

pub fn run(port: &str, mode: &str) -> io::Result<()> {
    let short = Duration::from_millis(SHORT_MS);
    let metrics = Arc::new(ServerMetrics::new());
    let mut options = ServerOptions {
        max_body_bytes: 16 << 20, observer: Some(metrics.clone()),
        tunnel_authority: Some("example.org:443".to_owned()), ..ServerOptions::default()
    };
    match mode {
        "body" => options.body_timeout = short,
        "write" => options.write_timeout = short,
        _ => {}
    }
    if mode == "hosted" { return hosted(port, options, &metrics); }
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    if mode == "stop" || mode == "expire" { return stopping(server, &metrics, mode == "expire"); }
    println!("ready");
    if mode == "buffered" {
        // A buffered handler has no reader to lend.
        return server.serve(|request| {
            if request.path() == "/outcomes" { return outcomes(&metrics); }
            Response::duplex(200, |duplex| duplex.write(b"never"))
        });
    }
    server.serve_streaming(|request, body| handle(request, body, &metrics))
}
