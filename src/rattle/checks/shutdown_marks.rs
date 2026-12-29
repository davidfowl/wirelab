//! The Rattle host of tests/server/shutdown/vigil (#357). Public API only, and
//! the protocol of host.c there: GET /work/ID/MS holds a request for MS
//! milliseconds, a line on standard input stops the listener, and marks go to
//! standard output as `name(id) nanoseconds`.
//! An Instant has no number of its own. On Linux its debug form holds the
//! seconds and nanoseconds of CLOCK_MONOTONIC.
use http11::{Request, Response, Server, ServerOptions, ShutdownHandle};
use std::io;
use std::time::{Duration, Instant};

fn nanoseconds(now: Instant) -> u64 {
    let text = format!("{now:?}");
    let mut numbers = text.split(|c: char| !c.is_ascii_digit()).filter_map(|part| part.parse::<u64>().ok());
    numbers.next().unwrap_or(0) * 1_000_000_000 + numbers.next().unwrap_or(0)
}

fn mark(name: &str) {
    println!("{name} {}", nanoseconds(Instant::now()));
}

fn work(target: &str) -> Option<(u64, u64)> {
    let (id, ms) = target.strip_prefix("/work/")?.split_once('/')?;
    Some((id.parse().ok()?, ms.parse().ok()?))
}

fn handle(control: &ShutdownHandle, cooperates: bool, request: Request) -> Response {
    let Some((id, ms)) = work(&request.target) else { return Response::text(404, ""); };
    mark(&format!("started({id})"));
    if !cooperates {
        std::thread::sleep(Duration::from_millis(ms));
        return Response::text(200, "done");
    }
    let end = Instant::now() + Duration::from_millis(ms);
    while Instant::now() < end {
        if control.is_cancelled() {
            mark(&format!("cut({id})"));
            return Response::text(503, "");
        }
        std::thread::sleep(Duration::from_millis(1));
    }
    Response::text(200, "done")
}

// GRACE_MS PORT [ignore-cancel|race]
fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let number = |i: usize| args.get(i).and_then(|s| s.parse::<u64>().ok()).ok_or(io::ErrorKind::InvalidInput);
    let (grace, port) = (number(0)?, number(1)?);
    let cooperates = args.get(2).map(String::as_str) != Some("ignore-cancel");
    // The pool of shutdown.vigil. In a race of sixty clients nobody waits for a worker.
    let workers = if args.get(2).map(String::as_str) == Some("race") { 64 } else { 2 };
    let options = ServerOptions { workers, ..ServerOptions::default() };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(Duration::from_millis(grace))?;
    let control = server.shutdown_handle();
    let stopper = control.clone();
    println!("port {port}");
    let waiting = std::thread::spawn(move || {
        let mut line = String::new();
        if io::stdin().read_line(&mut line).unwrap_or(0) > 0 {
            mark("stop_began");
            stopper.stop().unwrap();
        }
    });
    let result = server.serve(|request| handle(&control, cooperates, request))?;
    mark("stopped");
    println!("result {result:?}");
    waiting.join().unwrap();
    Ok(())
}
