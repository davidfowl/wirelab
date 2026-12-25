//! Bind-only rollout probe. Both revisions use the same handler and stop on stdin EOF.
use http11::{Request, Response, Server, ServerOptions};
use std::io;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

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
    // Do not silently bind when the supervisor supplies a listening descriptor.
    if port == 0 || args.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }

    let options = ServerOptions { workers: 64, ..ServerOptions::default() };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(Duration::from_secs(5))?;
    let control = server.shutdown_handle();
    let stopping = std::thread::spawn(move || {
        let eof = io::copy(&mut io::stdin(), &mut io::sink());
        control.stop()?;
        eof
    });
    let calls = AtomicUsize::new(0);
    let result = server.serve(|request| {
        calls.fetch_add(1, Ordering::Relaxed);
        reply(request, name)
    })?;
    stopping.join().unwrap()?;
    println!("{result:?} {}", calls.load(Ordering::Relaxed));
    Ok(())
}
