// #100. Use the listener's Slot path. serve_transport skips the idle probe.
// Each step is one transport read, independent of how often BufReader is polled.
use super::{phase::{Door, Phase}, ExchangeOutcome, Response, ServerMetrics, ServerOptions, ServerProtocol,
            ServerTransport, TimedRead};
use std::cell::{Cell, RefCell};
use std::io::{self, BufRead, BufReader, ErrorKind, Read, Write};
use std::sync::Arc;
use std::time::Duration;

type Step = Result<&'static [u8], ErrorKind>;
const WARM: Step = Ok(b"HEAD /warm HTTP/1.1\r\nHost: test\r\n\r\n");
const NEXT: Step = Ok(b"GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n");
const INTERRUPT: Step = Err(ErrorKind::Interrupted);
const BLOCKED: Step = Err(ErrorKind::WouldBlock);
const PROBE: Duration = Duration::from_millis(100);
const LONG: Duration = Duration::from_secs(10);

#[derive(Default)]
struct Peer {
    reads: std::collections::VecDeque<Step>,
    wire: Vec<u8>,
    armed: RefCell<Vec<Duration>>,
    arm_error: Option<ErrorKind>,
}

impl Read for Peer {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let data = self.reads.pop_front().expect("unexpected transport read")?;
        dst[..data.len()].copy_from_slice(data);
        Ok(data.len())
    }
}

impl Write for Peer {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        self.wire.extend_from_slice(data);
        Ok(data.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl TimedRead for Peer {
    fn read_timeout(&self, left: Duration) -> io::Result<()> {
        self.armed.borrow_mut().push(left);
        if let Some(error) = self.arm_error { return Err(error.into()); }
        Ok(())
    }
}

impl ServerTransport for Peer {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

#[derive(Clone, Copy, PartialEq)]
enum End { Eof, Failed, Served, Rejected }

fn check(steps: &[Step], end: End) {
    for reused in [false, true] {
        let mut peer = Peer::default();
        let mut expected = Vec::new();
        if reused {
            peer.reads.push_back(WARM);
            expected.push("HEAD /warm");
        }
        peer.reads.extend(steps);
        if end == End::Served { expected.push("GET /next"); }

        let metrics = Arc::new(ServerMetrics::new());
        let server = ServerProtocol::new(ServerOptions {
            workers: 1, observer: Some(metrics.clone()), ..ServerOptions::default()
        }).unwrap();
        let door = Door::new(1);
        let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        assert!(door.ready(0, &|| false));
        assert!(door.enter(&|_, _| panic!("unexpected eviction"), &|| false));
        let mut reader = BufReader::new(peer);
        let mut calls = Vec::new();
        let result = server.session(&mut reader, true, super::Capture::Full, &mut |req, _, _, _| {
            calls.push(format!("{} {}", req.method, req.path()));
            Some(Response::text(200, "ok"))
        }, None, Some((&door.slot(0, &queue), &|_, _| Ok(true))));
        door.clear(0);
        door.leave(0);

        let peer = reader.into_inner();
        let wire = std::str::from_utf8(&peer.wire).unwrap();
        let rejected = usize::from(end == End::Rejected);
        // A GET queued behind a terminal result must stay unread.
        let unread = usize::from(matches!(end, End::Eof | End::Failed));
        assert_eq!(peer.reads.len(), unread, "reused={reused}, calls={calls:?}");
        assert_eq!(calls, expected);
        assert_eq!(result.is_some(), end != End::Failed);
        assert_eq!(wire.matches("HTTP/1.1 ").count(), expected.len() + rejected);
        assert_eq!(wire.matches("HTTP/1.1 200 ").count(), expected.len());
        assert_eq!(wire.matches("HTTP/1.1 400 ").count(), rejected);
        for bucket in ExchangeOutcome::ALL {
            let count = match bucket {
                ExchangeOutcome::Completed => expected.len(),
                ExchangeOutcome::Rejected => rejected,
                _ => 0,
            };
            assert_eq!(metrics.count(bucket), count as u64, "{bucket:?}, reused={reused}");
        }
    }
}

#[test]
fn eof_ends_session() { check(&[Ok(b""), NEXT], End::Eof); }

#[test]
fn read_error_ends_session() { check(&[Err(ErrorKind::Other), NEXT], End::Failed); }

#[test]
fn host_timeout_ends_session() { check(&[Err(ErrorKind::TimedOut), NEXT], End::Failed); }

#[test]
fn interrupted_read_retries() { check(&[INTERRUPT, NEXT], End::Served); }

#[test]
fn repeated_interrupts_retry() { check(&[INTERRUPT, INTERRUPT, NEXT], End::Served); }

#[test]
fn interrupted_read_preserves_syntax_rejection() {
    // RFC 9112 §3.2 requires 400 for a missing Host even after a retry.
    check(&[INTERRUPT, Ok(b"GET /bad HTTP/1.1\r\n\r\n")], End::Rejected);
}

// #131. A prompt first byte needs just the capped read. The second
// request is already buffered, and a later refill uses the head budget.
#[test]
fn prompt_and_buffered_heads_skip_poll() {
    let door = Door::new(1);
    let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let slot = door.slot(0, &queue);
    let mut reader = BufReader::new(Peer::default());
    reader.get_mut().reads.push_back(Ok(b"A"));
    reader.get_mut().reads.push_back(Ok(b"BC"));
    let ready = |_: &Peer, _: Duration| panic!("polled a prompt or buffered request");
    let mut head = Phase::new(&mut reader, LONG);
    assert!(head.first_byte((&slot, &ready)).unwrap());
    assert_eq!(head.fill_buf().unwrap(), b"A");
    head.consume(1);
    assert_eq!(head.fill_buf().unwrap(), b"BC");
    head.consume(1);
    let mut next = Phase::new(&mut reader, LONG);
    assert!(next.first_byte((&slot, &ready)).unwrap());
    assert_eq!(next.fill_buf().unwrap(), b"C");
    let armed = reader.get_ref().armed.borrow();
    assert_eq!(armed.len(), 2);
    assert_eq!(armed[0], PROBE);
    assert!(PROBE < armed[1] && armed[1] <= LONG);
}

#[test]
fn short_budgets_poll_before_read() {
    for limit in [PROBE / 2, PROBE] {
        let door = Door::new(1);
        let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let mut reader = BufReader::new(Peer::default());
        reader.get_mut().reads.push_back(NEXT);
        let mut head = Phase::new(&mut reader, limit);
        let wait = Cell::new(Duration::ZERO);
        let ready = |peer: &Peer, left: Duration| {
            assert!(peer.armed.borrow().is_empty());
            assert!(wait.replace(left).is_zero());
            Ok(true)
        };
        assert!(head.first_byte((&door.slot(0, &queue), &ready)).unwrap());
        let armed = reader.get_ref().armed.borrow();
        assert_eq!(armed.len(), 1);
        assert!(!armed[0].is_zero() && armed[0] <= wait.get() && wait.get() <= limit);
    }
}

#[test]
fn setup_failure_does_not_enter_poll() {
    let door = Door::new(1);
    let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let mut reader = BufReader::new(Peer { arm_error: Some(ErrorKind::WouldBlock), ..Peer::default() });
    reader.get_mut().reads.push_back(NEXT);
    let mut head = Phase::new(&mut reader, LONG);
    let error = head.first_byte((&door.slot(0, &queue), &|_, _| panic!("retried failed timeout setup"))).unwrap_err();
    assert_eq!(error.kind(), ErrorKind::WouldBlock);
    assert_eq!(head.read_error, Some(ErrorKind::WouldBlock));
    assert!(!head.saw_byte);
    assert_eq!(reader.get_ref().reads.len(), 1);
}

#[test]
fn only_the_capped_read_can_retry_would_block() {
    let door = Door::new(1);
    let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let mut reader = BufReader::new(Peer::default());
    reader.get_mut().reads.extend([BLOCKED, BLOCKED, NEXT]);
    let mut head = Phase::new(&mut reader, LONG);
    let polled = Cell::new(false);
    let ready = |_: &Peer, _: Duration| {
        assert!(!polled.replace(true));
        Ok(true)
    };
    let error = head.first_byte((&door.slot(0, &queue), &ready)).unwrap_err();
    assert!(polled.get());
    assert_eq!(error.kind(), ErrorKind::WouldBlock);
    assert_eq!(head.read_error, Some(ErrorKind::WouldBlock));
    assert!(head.timed_out && !head.expired && !head.saw_byte);
    assert_eq!(reader.get_ref().reads.len(), 1);
}

// Readiness is only a hint. A short poll or signal must never grant
// the next read a fresh budget. Buffered bytes bypass polling entirely.
#[test]
fn readiness_retries_preserve_budget() {
    for first in [BLOCKED, INTERRUPT] {
        retry_after(first);
    }
}

fn retry_after(first: Step) {
    let door = Door::new(1);
    let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let slot = door.slot(0, &queue);
    let mut reader = BufReader::new(Peer::default());
    reader.get_mut().reads.extend([first, NEXT]);
    let mut head = Phase::new(&mut reader, LONG);
    let attempts = Cell::new(0);
    let previous = Cell::new(LONG);
    let ready = |peer: &Peer, left: Duration| {
        assert_eq!(&*peer.armed.borrow(), &[PROBE]);
        assert!(!left.is_zero() && left <= previous.replace(left));
        attempts.set(attempts.get() + 1);
        match attempts.get() {
            1 => Ok(false),
            2 => Err(ErrorKind::Interrupted.into()),
            3 => Ok(true),
            _ => panic!("readiness retried after data"),
        }
    };
    assert!(head.first_byte((&slot, &ready)).unwrap());
    assert!(head.first_byte((&slot, &ready)).unwrap());
    assert_eq!(attempts.get(), 3);
    assert_eq!(head.read_error, None);
    assert!(!head.timed_out && !head.expired && head.saw_byte);
    let armed = reader.get_ref().armed.borrow();
    assert_eq!(armed.len(), 2);
    assert!(PROBE < armed[1] && armed[1] <= previous.get());
}

#[test]
fn readiness_error_preserves_unread_bytes() {
    let door = Door::new(1);
    let queue = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    let mut reader = BufReader::new(Peer::default());
    reader.get_mut().reads.extend([BLOCKED, NEXT]);
    let mut head = Phase::new(&mut reader, LONG);
    let error = head.first_byte((&door.slot(0, &queue), &|_, _| Err(ErrorKind::Other.into()))).unwrap_err();
    assert_eq!(error.kind(), ErrorKind::Other);
    assert_eq!(head.read_error, Some(ErrorKind::Other));
    assert!(!head.saw_byte);
    assert_eq!(reader.get_ref().reads.len(), 1);
}
