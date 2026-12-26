//! Latest-message long polling, event streams and an opaque Upgrade channel.
use http11::{Request, RequestBody, Response, Server, ServerHandoff, ServerOptions};
use std::io::{self, Read, Write};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

#[derive(Default)]
struct Latest {
    version: u64,
    bytes: Vec<u8>,
    stopping: bool,
}

#[derive(Default)]
struct Feed {
    latest: Mutex<Latest>,
    changed: Condvar,
    event_count: Option<u64>,
}

fn empty(status: usize) -> Response { Response::new(status, Vec::new()) }

impl Feed {
    fn post(&self, bytes: Vec<u8>) -> Response {
        let mut latest = self.latest.lock().unwrap();
        let Some(version) = latest.version.checked_add(1) else { return empty(503) };
        latest.version = version;
        latest.bytes = bytes;
        self.changed.notify_all();
        empty(204)
    }

    fn poll(&self, target: &str, timeout: Duration) -> Response {
        let Some(after) = target.strip_prefix("/poll?after=").and_then(|n| n.parse::<u64>().ok())
            else { return empty(400) };
        let (latest, _) = self.changed.wait_timeout_while(
            self.latest.lock().unwrap(), timeout, |m| !m.stopping && m.version <= after,
        ).unwrap();
        if latest.version > after { Response::new(200, latest.bytes.clone()) } else { empty(204) }
    }

    fn events(self: &Arc<Self>, period: Duration, padded: bool) -> Response {
        let feed = self.clone();
        let mut response = Response::stream(200, None, move |writer| {
            // An SSE comment fills a stalled reader's window without changing
            // the event data. Reuse one frame, including the comment, per stream.
            let prefix = if padded { 1 + 32_768 + 1 } else { 0 };
            let mut frame = Vec::with_capacity(prefix + 28); // data, 20 digits and two LFs
            if padded {
                frame.resize(prefix, b'x');
                frame[0] = b':';
                frame[prefix - 1] = b'\n';
            }
            // The library gives the entire stream one write deadline.
            // A stalled socket must never hold the publisher's lock.
            for n in 0u64.. {
                frame.truncate(prefix);
                write!(frame, "data: {n}\n\n")?;
                writer.write(&frame)?;
                // Return immediately so the library can send the last chunk.
                if feed.event_count == Some(n + 1) { break; }
                let (latest, _) = feed.changed.wait_timeout_while(
                    feed.latest.lock().unwrap(), period, |m| !m.stopping,
                ).unwrap();
                if latest.stopping { break; }
            }
            Ok(())
        });
        response.headers.push(("Content-Type".to_owned(), b"text/event-stream".to_vec()));
        response
    }

    fn handle(self: &Arc<Self>, req: Request, body: &mut RequestBody<'_>, event: Duration, poll: Duration) -> Response {
        // The producer owns the remaining upload. Reading it here would
        // leave a client waiting for the first echo before sending more.
        if req.method == "POST" && req.path() == "/duplex" {
            return Response::duplex(200, |duplex| {
                let mut buffer = [0; 8192];
                loop {
                    let n = duplex.read(&mut buffer)?;
                    if n == 0 { return Ok(()); }
                    duplex.write(&buffer[..n])?;
                }
            });
        }
        // The server answers a failed read itself, whatever we return.
        let mut bytes = Vec::new();
        if body.read_to_end(&mut bytes).is_err() { return empty(400); }
        match (req.method.as_str(), req.path()) {
            ("GET", "/events") => self.events(event, false),
            ("GET", "/events/padded") => self.events(event, true),
            ("GET", "/poll") => self.poll(&req.target, poll),
            ("POST", "/message") => self.post(bytes),
            ("GET", "/upgrade") if req.upgrade_protocol.is_some() => Response::accept_upgrade(echo),
            _ => empty(404),
        }
    }
}

// RFC 9110 §7.8. After 101 these are opaque bytes, even if they look like HTTP.
fn echo(channel: &mut dyn ServerHandoff) -> io::Result<()> {
    let mut buffer = [0; 8192];
    loop {
        let n = channel.read(&mut buffer)?;
        if n == 0 { return Ok(()); }
        channel.write_all(&buffer[..n])?;
        channel.flush()?;
    }
}

fn main() -> io::Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if !(5..=7).contains(&args.len()) { return Err(io::ErrorKind::InvalidInput.into()); }
    let number = |index: usize, max: u64| args[index].parse::<u64>().ok()
        .filter(|&n| n > 0 && n <= max).ok_or(io::ErrorKind::InvalidInput);
    let port = number(0, u16::MAX as u64)? as u16;
    let workers = number(1, usize::MAX as u64)? as usize;
    let event = Duration::from_millis(number(2, u64::MAX)?);
    let poll = Duration::from_millis(number(3, u64::MAX)?);
    let grace = Duration::from_millis(number(4, u64::MAX)?);
    let mut options = ServerOptions {
        workers, max_connections: workers.max(512), max_body_bytes: 8192, upgrade_protocol: Some("echo".to_owned()),
        ..ServerOptions::default()
    };
    if args.len() >= 6 {
        options.write_timeout = Duration::from_millis(number(5, 86_400_000)?);
    }
    let event_count = if args.len() == 7 { Some(number(6, 1_000_000)?) } else { None };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(grace)?;
    let stop = server.shutdown_handle();
    let feed = Arc::new(Feed { event_count, ..Feed::default() });
    std::thread::scope(|scope| -> io::Result<()> {
        let listener = scope.spawn(|| server.serve_streaming(|req, body| feed.handle(req, body, event, poll)));
        println!("ready");
        let mut command = String::new();
        io::stdin().read_line(&mut command)?;
        feed.latest.lock().unwrap().stopping = true;
        feed.changed.notify_all();
        stop.stop()?;
        let outcome = listener.join().unwrap()?;
        println!("stopped {outcome:?}");
        Ok(())
    })
}
