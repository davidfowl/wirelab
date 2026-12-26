//! Rollout probe: port, generation, optional inherited listener and receipts mode.
use http11::{GracefulServer, Request, Response, Server, ServerOptions};
use std::io::{self, Write};
use std::net::TcpListener;
use std::os::fd::FromRawFd;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::Duration;

// Only the synthetic rollout uses this ledger. Appending is the application
// effect. A lost reply alone cannot justify retrying it (RFC 9110 §9.2.2).
// Preserve duplicates through drain so the driver can detect them.
const MAX_POSTS: usize = 1_000_000;

fn post_id(request: &Request) -> Option<u32> {
    let digits = request.target.strip_prefix("/?")?.strip_suffix('-')?;
    if digits.starts_with('0') || !digits.bytes().all(|b| b.is_ascii_digit())
        || request.body.len() != 9000 || request.body.iter().any(|&b| b != b'p') {
        return None;
    }
    digits.parse::<u32>().ok().filter(|&n| n > 0 && n <= MAX_POSTS as u32)
}

fn reply(request: Request, name: u8) -> Response {
    if request.path() == "/large" {
        // Match the other probes: 8 MiB streamed in 16 KiB writes so a
        // graceful stop can arrive with part of the response still in flight.
        const BLOCK: usize = 16 * 1024;
        const WRITES: usize = 512;
        return Response::stream(200, Some(WRITES * BLOCK), move |body| {
            let block = [name; BLOCK];
            for _ in 0..WRITES { body.write(&block)?; }
            Ok(())
        });
    }
    // Keep the query's leading '?' and echo the decoded upload length.
    let query = &request.target[request.path().len()..];
    Response::new(200, format!("{}{query}{}", char::from(name), request.body.len()).into_bytes())
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().and_then(|s| s.parse::<u16>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    let name = match args.next().as_deref() {
        Some("o") => b'o',
        Some("n") => b'n',
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    let inherited = args.next();
    let receipts = match args.next().as_deref() {
        None => false,
        Some("receipts") if inherited.is_some() => true,
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    if port == 0 || args.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }

    let options = ServerOptions { workers: 64, ..ServerOptions::default() };
    let grace = Duration::from_secs(5);
    let server = if let Some(raw) = inherited {
        let fd = raw.parse::<i32>().ok().filter(|&n| n >= 3).ok_or(io::ErrorKind::InvalidInput)?;
        // SAFETY: run.py passes a dedicated, open, nonblocking TCP listener
        // via pass_fds. Only this child handle is ours. The supervisor keeps
        // its own descriptor and the shared accept queue across generations.
        let listener = unsafe { TcpListener::from_raw_fd(fd) };
        if listener.local_addr()?.port() != port { return Err(io::ErrorKind::InvalidInput.into()); }
        GracefulServer::from_listener(listener, options, grace)?
    } else {
        Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(grace)?
    };
    let control = server.shutdown_handle();
    let stopping = std::thread::spawn(move || {
        let eof = io::copy(&mut io::stdin(), &mut io::sink());
        control.stop()?;
        eof
    });
    let calls = AtomicUsize::new(0);
    let posts = Mutex::new(Vec::new());
    let result = server.serve(|request| {
        calls.fetch_add(1, Ordering::Relaxed);
        if receipts && request.method == "POST" {
            let Some(id) = post_id(&request) else { return Response::new(400, Vec::new()) };
            let mut ledger = posts.lock().unwrap();
            if ledger.len() == MAX_POSTS { return Response::new(503, Vec::new()); }
            ledger.push(id);
        }
        reply(request, name)
    })?;
    stopping.join().unwrap()?;
    println!("{result:?} {}", calls.load(Ordering::Relaxed));
    if receipts {
        let posts = posts.into_inner().unwrap();
        let mut output = io::BufWriter::new(io::stdout());
        write!(output, "Posts {}", posts.len())?;
        for id in posts { write!(output, " {id}")?; }
        writeln!(output)?;
        output.flush()?;
    }
    Ok(())
}
