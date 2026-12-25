// Compiled as the native handler_checks entry point in a temporary tree.
// All schedules are sequential. Only the second successful read moves time.
use http11::{ServerOptions, ServerProtocol, ServerTransport, TimedRead, Response};
use std::cell::{Cell, RefCell};
use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

const START: usize = 17;

struct Peer<'a> {
    input: Vec<u8>,
    cut: usize,
    tick: usize,
    now: Arc<AtomicUsize>,
    reads: &'a Cell<usize>,
    armed: Cell<usize>,
    writes: &'a RefCell<Vec<u8>>,
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let count = self.reads.get();
        assert!(count < 2);
        assert_eq!(self.armed.get(), count + 1);
        let part = if count == 0 { &self.input[..self.cut] } else { &self.input[self.cut..] };
        dst[..part.len()].copy_from_slice(part);
        self.reads.set(count + 1);
        if count == 1 { self.now.store(START + self.tick, Ordering::SeqCst); }
        Ok(part.len())
    }
}

impl TimedRead for Peer<'_> {
    fn test_clock(&self) -> Option<Arc<AtomicUsize>> { Some(self.now.clone()) }
    fn read_timeout(&self, left: Duration) -> io::Result<()> {
        assert_eq!(self.armed.get(), self.reads.get());
        self.armed.set(self.armed.get() + 1);
        if self.reads.get() == 1 { assert_eq!(left, Duration::from_secs(1)); }
        Ok(())
    }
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

// Only the 29 bytes of each IMF-fixdate vary. The second reply has a
// distinct status so a duplicate of the first cannot stand in for it.
fn after_date<'a>(bytes: &'a [u8], prefix: &[u8]) -> &'a [u8] {
    assert!(bytes.starts_with(prefix));
    let date = &bytes[prefix.len()..];
    assert!(date[..29].iter().all(|&b| (32..=126).contains(&b)));
    assert_eq!(&date[25..31], b" GMT\r\n");
    &date[31..]
}

fn schedule(mode: &str, cut: &str, tick: usize) {
    let chunked = cut != "fixed" && cut != "fixed-last";
    let framing = if chunked { "Transfer-Encoding: chunked\r\nTrailer: X-End" }
                  else { "Content-Length: 4" };
    let head = format!("POST /body HTTP/1.1\r\nHost: a\r\n{}\r\n\r\n", framing);
    let payload = if chunked { "4\r\nabcd\r\n0\r\nX-End: yes\r\n\r\n" } else { "abcd" };
    let offset = match cut {
        "fixed" => 0,
        "fixed-last" => 3,
        "chunk" => 3,
        "chunk-last" => 6,
        "trailer" => payload.len() - 1,
        _ => unreachable!(),
    };
    let reads = Cell::new(0);
    let writes = RefCell::new(Vec::new());
    let peer = Peer {
        input: format!("{}{}GET /next HTTP/1.1\r\nHost: a\r\n\r\n", head, payload).into_bytes(),
        now: Arc::new(AtomicUsize::new(START)), armed: Cell::new(0),
        cut: head.len() + offset, tick, reads: &reads, writes: &writes,
    };
    let options = ServerOptions { body_timeout: Duration::from_secs(1), max_requests: 2,
                                  ..ServerOptions::default() };
    let server = ServerProtocol::new(options).unwrap();
    let mut events = String::new();
    let result = if mode == "buffer" {
        server.serve_transport(peer, |req| {
            if req.path() == "/next" {
                events.push('N');
                return Response::new(200, Vec::new());
            } else {
                assert_eq!(req.path(), "/body");
                assert_eq!(req.body, b"abcd".to_vec());
                assert_eq!(req.trailers.len(), if chunked { 1 } else { 0 });
                if chunked { assert_eq!(req.trailers[0].1, b"yes".to_vec()); }
                events.push('B');
            }
            Response::new(204, Vec::new())
        })
    } else {
        server.serve_transport_streaming(peer, |req, body| {
            assert!(req.body.is_empty() && req.trailers.is_empty());
            if req.path() == "/next" {
                events.push('N');
                return Response::new(200, Vec::new());
            }
            assert_eq!(req.path(), "/body");
            events.push('S');
            if mode == "drain" {
                if body.drain().is_err() { events.push('F'); }
            } else {
                loop {
                    let mut buf = [0xff; 4];
                    match body.read(&mut buf) {
                        Ok(n) => {
                            assert!(buf[n..].iter().all(|&b| b == 0xff));
                            if n == 0 { break; }
                            events.push_str(std::str::from_utf8(&buf[..n]).unwrap());
                        }
                        Err(_) => {
                            assert_eq!(buf, [0xff; 4]);
                            events.push('F');
                            break;
                        }
                    }
                }
            }
            if body.is_complete() {
                let trailers = body.trailers().unwrap();
                assert_eq!(trailers.len(), if chunked { 1 } else { 0 });
                if chunked { assert_eq!(trailers[0].1, b"yes".to_vec()); }
                events.push('E');
            } else {
                assert!(body.trailers().is_none());
                let mut retry = [0xff; 4];
                assert!(body.read(&mut retry).is_err());
                assert_eq!(retry, [0xff; 4]);
                assert!(!body.is_complete() && body.trailers().is_none());
            }
            Response::new(204, Vec::new())
        })
    };
    assert_eq!(reads.get(), 2);
    let bytes = writes.borrow();
    if result.is_some() {
        let rest = after_date(&bytes, b"HTTP/1.1 204 \r\nDate: ");
        let tail = after_date(rest, b"\r\nHTTP/1.1 200 OK\r\nDate: ");
        assert_eq!(tail, b"Connection: close\r\nContent-Length: 0\r\n\r\n");
    } else {
        assert!(bytes.is_empty());
    }
    println!("{mode},{cut},{tick},{events},{},{}", result.is_some(), !bytes.is_empty());
}

fn main() {
    for mode in ["buffer", "pull", "drain"] {
        for cut in ["fixed", "fixed-last", "chunk", "chunk-last", "trailer"] {
            for tick in [999999999, 1000000000, 1000000001] {
                schedule(mode, cut, tick);
            }
        }
    }
}
