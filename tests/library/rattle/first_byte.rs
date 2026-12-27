// #100. Use the listener's Slot path. serve_transport skips the idle probe.
// Each step is one transport read, independent of how often BufReader is polled.
use super::{phase::{Budget, Phase}, room::{Room, Rules}, ExchangeOutcome, Response, ServerMetrics, ServerOptions, ServerProtocol,
            ServerTransport, TimedRead};
use std::cell::RefCell;
use std::io::{self, BufRead, BufReader, ErrorKind, Read, Write};
use std::sync::Arc;
use std::time::{Duration, Instant};

type Step = Result<&'static [u8], ErrorKind>;
const WARM: Step = Ok(b"HEAD /warm HTTP/1.1\r\nHost: test\r\n\r\n");
const NEXT: Step = Ok(b"GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n");
const INTERRUPT: Step = Err(ErrorKind::Interrupted);
const BLOCKED: Step = Err(ErrorKind::WouldBlock);
const PROBE: Duration = Duration::from_millis(100);
const LONG: Duration = Duration::from_secs(10);

fn room() -> (Room, std::net::TcpListener) {
    let rules = Rules { connections: 1, header_timeout: LONG, body_timeout: LONG, write_timeout: LONG, unsent: 0, drain_timeout: PROBE, retry_delay: PROBE };
    (Room::new(rules, false).unwrap(), std::net::TcpListener::bind("127.0.0.1:0").unwrap())
}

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
        let (room, queue) = room();
        let mut reader = BufReader::new(peer);
        let mut calls = Vec::new();
        let result = server.session(&mut reader, true, super::Capture::Full, &mut |req, _, _, _| {
            calls.push(format!("{} {}", req.method, req.path()));
            Some(Response::text(200, "ok"))
        }, None, Some((&room.script(&queue, 1, None), &|_, _| false)));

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
fn prompt_and_buffered_heads_stay() {
    let (room, queue) = room();
    let slot = room.script(&queue, 1, None);
    let mut reader = BufReader::new(Peer::default());
    reader.get_mut().reads.push_back(Ok(b"A"));
    reader.get_mut().reads.push_back(Ok(b"BC"));
    let mut head = Phase::new(&mut reader, LONG);
    assert!(head.first_byte(&slot).unwrap());
    assert_eq!(head.fill_buf().unwrap(), b"A");
    head.consume(1);
    assert_eq!(head.fill_buf().unwrap(), b"BC");
    head.consume(1);
    // Nobody else is free now. A buffered request must still not part.
    let slot = room.script(&queue, 0, None);
    let mut next = Phase::new(&mut reader, LONG);
    assert!(next.first_byte(&slot).unwrap());
    assert_eq!(next.fill_buf().unwrap(), b"C");
    assert!(!slot.parting());
    let armed = reader.get_ref().armed.borrow();
    assert_eq!(armed.len(), 2);
    assert_eq!(armed[0], PROBE);
    assert!(PROBE < armed[1] && armed[1] <= LONG);
}

// A worker that is needed elsewhere, or has too little time to wait well,
// hands the connection back without touching the transport.
#[test]
fn parts_before_reading() {
    for (free, limit) in [(0, LONG), (1, PROBE), (1, PROBE / 2)] {
        let (room, queue) = room();
        let slot = room.script(&queue, free, None);
        let mut reader = BufReader::new(Peer::default());
        reader.get_mut().reads.push_back(NEXT);
        let mut head = Phase::new(&mut reader, limit);
        assert_eq!(head.first_byte(&slot).unwrap_err().kind(), ErrorKind::WouldBlock);
        assert!(slot.parting() && !head.saw_byte && !head.timed_out);
        assert!(reader.get_ref().armed.borrow().is_empty());
        assert_eq!(reader.get_ref().reads.len(), 1);
    }
}

#[test]
fn setup_failure_does_not_part() {
    let (room, queue) = room();
    let slot = room.script(&queue, 1, None);
    let mut reader = BufReader::new(Peer { arm_error: Some(ErrorKind::WouldBlock), ..Peer::default() });
    reader.get_mut().reads.push_back(NEXT);
    let mut head = Phase::new(&mut reader, LONG);
    assert_eq!(head.first_byte(&slot).unwrap_err().kind(), ErrorKind::WouldBlock);
    assert_eq!(head.read_error, Some(ErrorKind::WouldBlock));
    assert!(!head.saw_byte && !slot.parting());
    assert_eq!(reader.get_ref().reads.len(), 1);
}

// Readiness is only a hint. A wake without bytes hands the connection back
// again, and neither that nor a signal may renew the deadline.
#[test]
fn a_moved_wait_keeps_its_deadline() {
    let (room, queue) = room();
    let limit = Duration::from_millis(400);
    let started = Instant::now();
    let mut budget: Option<Budget> = None;
    for reads in [[BLOCKED].as_slice(), &[INTERRUPT, BLOCKED], &[INTERRUPT, NEXT]] {
        let slot = room.script(&queue, 1, budget.take());
        let mut reader = BufReader::new(Peer::default());
        reader.get_mut().reads.extend(reads);
        // The session offers a fresh budget each time.
        let mut head = Phase::new(&mut reader, limit);
        let ready = head.first_byte(&slot);
        let left = Duration::from_nanos(head.budget.remaining());
        assert!(left <= limit.saturating_sub(started.elapsed()) + Duration::from_millis(5), "{left:?}");
        assert!(!head.timed_out && head.read_error.is_none());
        assert_eq!(ready.is_ok(), reads.len() == 2 && reads[1].is_ok());
        assert_eq!(slot.parting(), ready.is_err());
        assert!(reader.get_ref().armed.borrow().iter().all(|wait| *wait <= PROBE));
        budget = Some(head_budget(&slot));
        std::thread::sleep(Duration::from_millis(60));
    }
}

fn head_budget(slot: &super::room::Slot<'_>) -> Budget {
    let mut budget = Budget::start(Duration::ZERO);
    slot.resume(&mut budget);
    budget
}
