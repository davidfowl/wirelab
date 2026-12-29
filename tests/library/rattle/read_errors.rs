// Temporary handler_checks entry point for #111. The TCP mode uses the
// ordinary outcome adapter. Scripted mode changes the reader's clock only
// while the second timeout setup or the second transport read is in flight.
// A pause of the process interrupts a read. In time, it is tried again with
// what is left, and here the deadline ends that try. Nothing else is.
mod outcomes;

use http11::{ExchangeOutcome, Response, ServerMetrics, ServerOptions, ServerProtocol, ServerTransport, TimedRead};
use std::cell::Cell;
use std::io::{self, Read, Write};
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

const START: usize = 17;
const LIMIT: usize = 300_000_000;
const PREFIX: &[u8] = b"POST /body HTTP/1.1\r\nHost: a\r\nContent-Length: 4\r\n\r\nab";

const EAGAIN: i32 = 11;
const EINTR: i32 = 4;

fn again(setup: bool, errno: i32, tick: usize) -> bool { !setup && errno == EINTR && tick < LIMIT }

struct Peer<'a> {
    now: Arc<AtomicUsize>,
    tick: usize,
    errno: i32,
    setup: bool,
    arms: &'a Cell<usize>,
    reads: &'a Cell<usize>,
}

impl Peer<'_> {
    fn again(&self) -> bool { again(self.setup, self.errno, self.tick) }

    fn fail(&self) -> io::Error {
        self.now.store(START + self.tick, Ordering::SeqCst);
        io::Error::from_raw_os_error(self.errno)
    }
}

impl TimedRead for Peer<'_> {
    fn test_clock(&self) -> Option<Arc<AtomicUsize>> { Some(self.now.clone()) }

    fn read_timeout(&self, left: Duration) -> io::Result<()> {
        assert_eq!(self.arms.get(), self.reads.get());
        let arm = self.arms.get() + 1;
        self.arms.set(arm);
        assert!(arm <= 2 + usize::from(self.again()), "unexpected retry");
        if arm == 2 {
            assert_eq!(left, Duration::from_nanos(LIMIT as u64));
            if self.setup { return Err(self.fail()); }
        }
        if arm == 3 { assert_eq!(left, Duration::from_nanos((LIMIT - self.tick) as u64)); }
        Ok(())
    }
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let call = self.reads.get() + 1;
        self.reads.set(call);
        assert_eq!(self.arms.get(), call);
        if call == 1 {
            dst[..PREFIX.len()].copy_from_slice(PREFIX);
            return Ok(PREFIX.len());
        }
        if call == 3 && self.again() {
            self.now.store(START + LIMIT, Ordering::SeqCst);
            return Err(io::Error::from_raw_os_error(EAGAIN));
        }
        assert!(call == 2 && !self.setup, "unexpected read after failure");
        Err(self.fail())
    }
}

impl Write for Peer<'_> {
    fn write(&mut self, _: &[u8]) -> io::Result<usize> { panic!("reply after transport failure") }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

fn schedule(mode: &str, operation: &str, errno: i32, tick: usize) {
    let arms = Cell::new(0);
    let reads = Cell::new(0);
    let peer = Peer {
        now: Arc::new(AtomicUsize::new(START)), tick, errno,
        setup: operation == "setup", arms: &arms, reads: &reads,
    };
    let reports = Arc::new(ServerMetrics::new());
    let options = ServerOptions {
        body_timeout: Duration::from_nanos(LIMIT as u64), max_requests: 2,
        observer: Some(reports.clone()), ..ServerOptions::default()
    };
    let server = ServerProtocol::new(options).unwrap();
    let mut calls = 0;
    let result = if mode == "buffer" {
        server.serve_transport(peer, |_| panic!("buffered dispatch after incomplete upload"))
    } else {
        server.serve_transport_streaming(peer, |request, body| {
            calls += 1;
            assert_eq!(request.path(), "/body");
            if mode == "pull" {
                let mut bytes = [0xff; 4];
                assert_eq!(body.read(&mut bytes).unwrap(), 2);
                assert!(body.read(&mut bytes[2..]).is_err());
                assert_eq!(bytes, [b'a', b'b', 0xff, 0xff]);
            } else {
                assert!(body.drain().is_err());
            }
            assert!(!body.is_complete());
            // The latched failure rejects a second application attempt locally.
            assert_eq!(body.drain().unwrap_err().kind(), io::ErrorKind::InvalidData);
            // A handler's nominal success cannot authorize output or reuse.
            Response::new(204, Vec::new())
        })
    };
    assert!(result.is_none());
    assert_eq!(calls, if mode == "buffer" { 0 } else { 1 });
    let more = usize::from(again(operation == "setup", errno, tick));
    assert_eq!(arms.get(), 2 + more);
    assert_eq!(reads.get(), if operation == "setup" { 1 } else { 2 + more });
    let mut total = 0;
    for outcome in ExchangeOutcome::ALL {
        let count = reports.count(outcome);
        total += count;
        if count != 0 { println!("{mode},{operation},{errno},{tick},{outcome:?}"); }
    }
    assert_eq!(total, 1);
}

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    if let Some(mode) = args.next() {
        assert!(mode == "--outcomes" || mode == "--outcomes-buffered");
        return outcomes::run(args.collect(), mode == "--outcomes-buffered");
    }
    for mode in ["buffer", "pull", "drain"] {
        for operation in ["setup", "read"] {
            // Linux EAGAIN, EINTR, ETIMEDOUT and EIO.
            for errno in [EAGAIN, EINTR, 110, 5] {
                for tick in [LIMIT - 1, LIMIT, LIMIT + 1] {
                    schedule(mode, operation, errno, tick);
                }
            }
        }
    }
    Ok(())
}
