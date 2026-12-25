// Compiled as the native handler_checks entry point in a temporary tree.
// All schedules are sequential. Only the second successful read moves time.
use http11::{ServerOptions, ServerProtocol, ServerTransport, TimedRead, Response};
use std::cell::Cell;
use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

struct Peer<'a> {
    input: Vec<u8>,
    cut: usize,
    tick: usize,
    now: Arc<AtomicUsize>,
    reads: &'a Cell<usize>,
    writes: &'a Cell<usize>,
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let count = self.reads.get();
        assert!(count < 2);
        let part = if count == 0 { &self.input[..self.cut] } else { &self.input[self.cut..] };
        dst[..part.len()].copy_from_slice(part);
        self.reads.set(count + 1);
        if count == 1 { self.now.store(self.tick, Ordering::SeqCst); }
        Ok(part.len())
    }
}

impl TimedRead for Peer<'_> {
    fn test_clock(&self) -> Option<Arc<AtomicUsize>> { Some(self.now.clone()) }
    fn read_timeout(&self, left: Duration) -> io::Result<()> {
        if self.reads.get() == 1 { assert_eq!(left, Duration::from_secs(1)); }
        Ok(())
    }
}

impl Write for Peer<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> {
        self.writes.set(self.writes.get() + src.len());
        Ok(src.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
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
    let writes = Cell::new(0);
    let peer = Peer {
        input: format!("{}{}GET /next HTTP/1.1\r\nHost: a\r\n\r\n", head, payload).into_bytes(),
        now: Arc::new(AtomicUsize::new(0)),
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
            } else {
                assert_eq!(req.body, b"abcd".to_vec());
                assert_eq!(req.trailers.len(), if chunked { 1 } else { 0 });
                if chunked { assert_eq!(req.trailers[0].1, b"yes".to_vec()); }
                events.push('B');
            }
            Response::new(204, Vec::new())
        })
    } else {
        server.serve_transport_streaming(peer, |req, body| {
            if req.path() == "/next" {
                events.push('N');
                return Response::new(204, Vec::new());
            }
            events.push('S');
            if mode == "drain" {
                if body.drain().is_err() { events.push('F'); }
            } else {
                loop {
                    let mut buf = [0xff; 4];
                    match body.read(&mut buf) {
                        Ok(0) => break,
                        Ok(n) => events.push_str(std::str::from_utf8(&buf[..n]).unwrap()),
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
            }
            Response::new(204, Vec::new())
        })
    };
    assert_eq!(reads.get(), 2);
    println!("{mode},{cut},{tick},{events},{},{}", result.is_some(), writes.get() > 0);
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
