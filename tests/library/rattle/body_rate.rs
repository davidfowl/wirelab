// Compiled as the native handler_checks entry point in a temporary tree by
// evidence/check-rattle-body-rate.py. A body earns one second for every
// 64 KiB of content received (#101). Only the transport moves time. The
// schedules match tests/library/blood/body_rate.blood.
use http11::{ExchangeOutcome, Response, ServerMetrics, ServerOptions, ServerProtocol, ServerTransport, TimedRead};
use std::cell::{Cell, RefCell};
use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

const START: usize = 17;
const SECOND: usize = 1_000_000_000;

struct Case {
    path: &'static str,
    chunked: bool,
    // Every read of `width` bytes takes late_ns. Otherwise the first `early`
    // bytes of content arrive at time zero and the rest at late_ns.
    paced: bool,
    width: usize,
    total: usize,
    early: usize,
    late_ns: usize,
    served: bool,
}

struct Peer<'a> {
    input: Vec<u8>,
    head: usize,
    case: &'a Case,
    now: Arc<AtomicUsize>,
    at: Cell<usize>,
    writes: &'a RefCell<Vec<u8>>,
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let at = self.at.get();
        // The first read brings the head and stops there.
        let mut end = if at < self.head { self.head } else { self.input.len() };
        if at >= self.head {
            let split = self.head + self.case.early;
            if self.case.paced { end = end.min(at + self.case.width); }
            else if at < split { end = split; }
        }
        let n = dst.len().min(end - at);
        dst[..n].copy_from_slice(&self.input[at..at + n]);
        self.at.set(at + n);
        let from = self.head + self.case.early;
        if at + n > from {
            let steps = if self.case.paced { (at + n - from) / self.case.width } else { 1 };
            self.now.store(START + steps * self.case.late_ns, Ordering::SeqCst);
        }
        Ok(n)
    }
}

impl TimedRead for Peer<'_> {
    fn test_clock(&self) -> Option<Arc<AtomicUsize>> { Some(self.now.clone()) }
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl Write for Peer<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> {
        self.writes.borrow_mut().extend_from_slice(src);
        Ok(src.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

fn run(case: &Case) -> bool {
    let framing = if case.chunked { "Transfer-Encoding: chunked".to_string() }
                  else { format!("Content-Length: {}", case.total) };
    let size = if case.chunked { format!("{:x}\r\n", case.total) } else { String::new() };
    let mut input = format!("POST /{} HTTP/1.1\r\nHost: a\r\n{framing}\r\n\r\n{size}", case.path).into_bytes();
    let head = input.len();
    input.resize(head + case.total, b'a');
    if case.chunked { input.extend_from_slice(b"\r\n0\r\n\r\n"); }
    let writes = RefCell::new(Vec::new());
    let peer = Peer { input, head, case, now: Arc::new(AtomicUsize::new(START)), at: Cell::new(0), writes: &writes };
    let metrics = Arc::new(ServerMetrics::new());
    let options = ServerOptions {
        body_timeout: Duration::from_secs(1), max_requests: 1, observer: Some(metrics.clone()),
        ..ServerOptions::default()
    };
    let server = ServerProtocol::new(options).unwrap();
    let mut seen = "";
    let mut count = 0;
    if case.path == "buffer" {
        let _ = server.serve_transport(peer, |req| {
            seen = "end";
            count = req.body.len();
            Response::new(204, Vec::new())
        });
    } else {
        let _ = server.serve_transport_streaming(peer, |_, body| {
            seen = "failed";
            if case.path == "drain" {
                if body.drain().is_ok() { seen = "end"; count = case.total; }
            } else {
                let mut piece = [0u8; 8192];
                while let Ok(n) = body.read(&mut piece) {
                    if n == 0 { seen = "end"; break; }
                    count += n;
                }
            }
            Response::new(204, Vec::new())
        });
    }
    let wanted = if case.served { "end" } else if case.path == "buffer" { "" } else { "failed" };
    let outcome = if case.served { ExchangeOutcome::Completed } else { ExchangeOutcome::BodyTimeout };
    let replied = writes.borrow().starts_with(b"HTTP/1.1 204 ");
    if seen == wanted && metrics.count(outcome) == 1 && replied == case.served
        && writes.borrow().is_empty() != case.served && (!case.served || count == case.total) { return true; }
    println!("body rate: /{} chunked={} {} width={} total={} early={} at={} expected served={}, saw '{seen}' and {count} bytes",
        case.path, case.chunked, if case.paced { "paced" } else { "split" }, case.width, case.total, case.early,
        case.late_ns, case.served);
    false
}

fn main() {
    let mut count = 0;
    let mut failed = 0;
    for path in ["buffer", "read", "drain"] {
        for chunked in [false, true] {
            for (paced, width, total, early, late_ns, served) in [
                // Four bytes take 1.2 s. A trickle gains nothing.
                (true, 1, 8, 0, 300_000_000, false),
                // 64 KiB earns exactly one second.
                (false, 1, 65540, 65536, 2 * SECOND - 1, true),
                (false, 1, 65540, 65536, 2 * SECOND, false),
                // One byte short earns nothing, whatever length was declared.
                (false, 1, 65540, 65535, SECOND - 1, true),
                (false, 1, 65540, 65535, SECOND, false),
                // The 64 KiB itself must arrive before the first deadline.
                (false, 1, 131072, 1, SECOND, false),
                (false, 1, 131076, 131072, 3 * SECOND - 1, true),
                (false, 1, 131076, 131072, 3 * SECOND, false),
                // 256 KiB at 80 KiB a second is served. At 63 KiB a second
                // the first 64 KiB is late by 40 ms.
                (true, 8192, 262144, 0, 100_000_000, true),
                (true, 8192, 262144, 0, 130_000_000, false),
            ] {
                let case = Case { path, chunked, paced, width, total, early, late_ns, served };
                if !run(&case) { failed += 1; }
                count += 1;
            }
        }
    }
    if failed != 0 { std::process::exit(1); }
    println!("{count} body rate schedules passed");
}
