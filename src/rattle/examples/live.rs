//! Latest-message long polling, event streams and an opaque Upgrade channel.
use http11::{Request, Response, Server, ServerHandoff, ServerOptions};
use std::io;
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

    fn events(self: &Arc<Self>, period: Duration) -> Response {
        let feed = self.clone();
        let mut response = Response::stream(200, None, move |writer| {
            // The library gives the entire stream one write deadline.
            // A stalled socket must never hold the publisher's lock.
            for n in 0u64.. {
                writer.write(format!("data: {n}\n\n").as_bytes())?;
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

    fn handle(self: &Arc<Self>, req: Request, event: Duration, poll: Duration) -> Response {
        match (req.method.as_str(), req.path()) {
            ("GET", "/events") => self.events(event),
            ("GET", "/poll") => self.poll(&req.target, poll),
            ("POST", "/message") => self.post(req.body),
            ("GET", "/upgrade") if req.upgrade_protocol.is_some() => Response::accept_upgrade(echo),
            // #83. A buffered echo cannot answer before the upload ends.
            ("POST", "/duplex") => empty(501),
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
    let mut args = std::env::args().skip(1);
    let mut number = || args.next().and_then(|s| s.parse::<u64>().ok())
        .filter(|&n| n > 0).ok_or(io::ErrorKind::InvalidInput);
    let port = u16::try_from(number()?).map_err(|_| io::ErrorKind::InvalidInput)?;
    let workers = usize::try_from(number()?).map_err(|_| io::ErrorKind::InvalidInput)?;
    let event = Duration::from_millis(number()?);
    let poll = Duration::from_millis(number()?);
    let grace = Duration::from_millis(number()?);
    let options = ServerOptions {
        workers, max_body_bytes: 8192, upgrade_protocol: Some("echo".to_owned()),
        ..ServerOptions::default()
    };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(grace)?;
    let stop = server.shutdown_handle();
    let feed = Arc::new(Feed::default());
    std::thread::scope(|scope| -> io::Result<()> {
        let listener = scope.spawn(|| server.serve(|req| feed.handle(req, event, poll)));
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
