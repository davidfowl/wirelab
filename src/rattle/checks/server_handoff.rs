// Transport and callback observations only. The public implementation owns
// the HTTP parser, eligibility decision and all writes of HTTP bytes.
use super::window::{Script, Trace};
use http11::{ExchangeObserver, ExchangeOutcome, Response, Server, ServerHandoff, ServerMetrics,
             ServerOptions, ServerProtocol, ServerTransport, TimedRead};
use std::cell::{Cell, RefCell};
use std::io::{self, BufRead, IoSlice, Read, Write};
use std::sync::{Arc, Mutex};
use std::time::Duration;

#[derive(Default)]
struct Observations {
    waits: Vec<Duration>,
    output_calls: usize,
    fetched: usize,
    flushed: usize,
    entry: Option<(usize, usize)>,
    payload: Vec<u8>,
}

struct Transport<'a> {
    stream: Script<'a>,
    trace: &'a Trace,
    mode: &'a str,
    events: Arc<Mutex<Observations>>,
}

impl Read for Transport<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if self.mode == "host-timeout" && self.trace.flushes.get() == 1 {
            return Err(io::ErrorKind::TimedOut.into());
        }
        let n = self.stream.read(dst)?;
        self.events.lock().unwrap().fetched += n;
        Ok(n)
    }
}

impl TimedRead for Transport<'_> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { self.stream.read_timeout(timeout) }
}

impl ServerTransport for Transport<'_> {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> {
        assert!(!timeout.is_zero());
        self.events.lock().unwrap().waits.push(timeout);
        Ok(())
    }
}

impl Write for Transport<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        // VectorPeer delegates every vector to this transport, including
        // attempts that return zero or fail without producing a byte.
        self.events.lock().unwrap().output_calls += 1;
        if self.trace.flushes.get() == 1 {
            if self.mode == "switch-zero" { return Ok(0); }
            if self.mode == "switch-interrupt" {
                self.mode = "accept";
                self.trace.write_fault.set(Some("interrupt"));
            }
        }
        if (self.mode == "late-data" && bytes == b"abc")
            || (self.mode == "late-end" && bytes.starts_with(b"0\r\n")) {
            self.trace.write_fault.set(Some("late"));
        }
        if self.mode == "write-error" {
            let left = 7usize.saturating_sub(self.trace.sent.borrow().len());
            if left == 0 { return Err(io::ErrorKind::BrokenPipe.into()); }
            return self.stream.write(&bytes[..left.min(bytes.len())]);
        }
        self.stream.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.events.lock().unwrap().output_calls += 1;
        if self.mode == "flush-error" || (self.mode == "switch-error" && self.trace.flushes.get() == 1) {
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        self.stream.flush()?;
        self.events.lock().unwrap().flushed = self.trace.sent.borrow().len();
        Ok(())
    }
}

fn options() -> ServerOptions {
    ServerOptions {
        tunnel_authority: Some("origin.test:443".to_owned()),
        upgrade_protocol: Some("chat/Ab".to_owned()),
        ..ServerOptions::default()
    }
}

// RFC 9110 §10.1.1 and RFC 9112 §9.3. Only a flush releases bytes
// to this peer. Each read requires the preceding response to be visible.
struct Buffered<'a> {
    steps: &'a [(&'a str, &'a str)],
    pending: Vec<u8>,
    visible: &'a RefCell<Vec<u8>>,
}

impl Read for Buffered<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let (expected, next) = self.steps[0];
        assert!(self.visible.borrow().ends_with(expected.as_bytes()), "read before flushing {expected:?}");
        assert!(self.pending.is_empty());
        self.visible.borrow_mut().clear();
        self.steps = &self.steps[1..];
        dst[..next.len()].copy_from_slice(next.as_bytes());
        Ok(next.len())
    }
}

impl TimedRead for Buffered<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Buffered<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl Write for Buffered<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.pending.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> {
        // One flush per completed response. Writing individual chunks
        // must not force a flush for every part.
        assert!(self.visible.borrow().is_empty() && !self.pending.is_empty());
        self.visible.borrow_mut().extend_from_slice(&self.pending);
        self.pending.clear();
        Ok(())
    }
}

fn buffered_writes() -> io::Result<()> {
    let server = ServerProtocol::new(options())?;
    let visible = RefCell::new(Vec::new());
    let steps = [
        ("", "POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 1\r\nExpect: 100-continue\r\n\r\n"),
        ("HTTP/1.1 100 Continue\r\n\r\n", "a"),
        ("Content-Length: 1\r\n\r\na", "GET /fixed HTTP/1.1\r\nHost: test\r\n\r\n"),
        ("Content-Length: 1\r\n\r\nb", "GET /chunks HTTP/1.1\r\nHost: test\r\nConnection: TE\r\nTE: trailers\r\n\r\n"),
        ("1\r\nc\r\n0\r\nX-End: ok\r\n\r\n", "HEAD /head HTTP/1.1\r\nHost: test\r\n\r\n"),
        ("Content-Length: 1\r\n\r\n", "GET /end HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n"),
    ];
    let peer = Buffered { steps: &steps, pending: Vec::new(), visible: &visible };
    let result = server.serve_transport(peer, |req| match req.path() {
        "/" => Response::new(200, req.body),
        "/fixed" => Response::stream(200, Some(1), |out| out.write(b"b")),
        "/chunks" => {
            let mut response = Response::stream(200, None, |out| out.write(b"c"));
            response.trailers.push(("X-End".to_owned(), b"ok".to_vec()));
            response
        }
        "/head" => Response::new(200, b"d".to_vec()),
        "/end" => Response::new(200, b"e".to_vec()),
        _ => panic!("unexpected request"),
    });
    assert!(result.is_some());
    assert!(visible.borrow().ends_with(b"Connection: close\r\nContent-Length: 1\r\n\r\ne"));
    visible.borrow_mut().clear();
    // Streaming dispatch consumes its own upload. Require a flushed grant
    // before the first read, and one final flush across both output chunks.
    let upload = [
        ("", "POST / HTTP/1.1\r\nHost: test\r\nConnection: close\r\nTransfer-Encoding: chunked\r\nExpect: 100-continue\r\n\r\n"),
        ("HTTP/1.1 100 Continue\r\n\r\n", "1\r\na\r\n0\r\n\r\n"),
    ];
    let peer = Buffered { steps: &upload, pending: Vec::new(), visible: &visible };
    let result = server.serve_transport_streaming(peer, |_, input| {
        let mut byte = [0];
        input.read_exact(&mut byte).unwrap();
        assert_eq!(&byte, b"a");
        input.drain().unwrap();
        Response::stream(200, None, |output| {
            output.write(b"b")?;
            output.write(b"c")
        })
    });
    assert!(result.is_some());
    assert!(visible.borrow().ends_with(b"1\r\nb\r\n1\r\nc\r\n0\r\n\r\n"));
    visible.borrow_mut().clear();

    let bad = Buffered { steps: &[("", "GET / HTTP/1.1\r\n\r\n")], pending: Vec::new(), visible: &visible };
    assert!(server.serve_transport(bad, |_| panic!("missing Host")).is_some());
    assert!(visible.borrow().starts_with(b"HTTP/1.1 400 "));
    assert!(visible.borrow().ends_with(b"Connection: close\r\nContent-Length: 0\r\n\r\n"));
    Ok(())
}

// No sleeping or peer timing. Fail the borrowed channel only after the
// switching head was flushed. A successful owner cannot erase a failure.
fn transport_outcomes(upgrade: &str) -> io::Result<()> {
    use ExchangeOutcome::{Completed, Rejected, TransportFailed};
    let cases = [
        ("host-timeout", TransportFailed),
        ("switch-error", TransportFailed),
        ("switch-zero", TransportFailed),
        ("switch-interrupt", Completed),
        ("write-error", Rejected),
    ];
    for (mode, expected) in cases {
        let metrics = Arc::new(ServerMetrics::new());
        let observer: Arc<dyn ExchangeObserver> = metrics.clone();
        let server = ServerProtocol::new(ServerOptions { observer: Some(observer), ..options() })?;
        let request = if mode == "write-error" { "GET / HTTP/1.1\r\n\r\n" } else { upgrade };
        let mut hex = Vec::new();
        emit(&mut hex, request.as_bytes())?;
        let trace = Trace::default();
        let peer = Transport {
            stream: trace.peer(4096, std::str::from_utf8(&hex).unwrap(), false)?,
            trace: &trace, mode, events: Arc::default(),
        };
        let mut calls = 0;
        let result = server.serve_transport(peer, |_| {
            calls += 1;
            Response::accept_upgrade(move |channel| {
                match mode {
                    "host-timeout" => assert_eq!(channel.read(&mut [0]).unwrap_err().kind(), io::ErrorKind::TimedOut),
                    "switch-error" => assert!(channel.flush().is_err()),
                    "switch-zero" => assert_eq!(channel.write_all(b"x").unwrap_err().kind(), io::ErrorKind::WriteZero),
                    "switch-interrupt" => channel.write_all(b"x")?,
                    _ => panic!("unexpected owner"),
                }
                Ok(())
            })
        });
        assert_eq!(calls, usize::from(expected != Rejected), "{mode}");
        assert_eq!(result.is_some(), expected == Completed, "{mode}");
        if expected == Rejected { assert_eq!(&*trace.sent.borrow(), b"HTTP/1."); }
        if expected == Completed { assert!(trace.sent.borrow().ends_with(b"\r\n\r\nx")); }
        for outcome in ExchangeOutcome::ALL {
            assert_eq!(metrics.count(outcome), u64::from(outcome == expected), "{mode} {outcome:?}");
        }
    }
    println!("{} custom transport outcome checks passed", cases.len());
    Ok(())
}

// Simulate a transport returning success after its requested wait, as
// can happen with OS timer rounding. No timing threshold is asserted.
pub fn write_budget() -> io::Result<()> {
    buffered_writes()?;
    const GET: &str = "GET / HTTP/1.1\r\nHost: test\r\n\r\n";
    const HEAD: &str = "HEAD / HTTP/1.1\r\nHost: test\r\n\r\n";
    const POST: &str = "POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 1\r\nExpect: 100-continue\r\n\r\na";
    const CONNECT: &str = "CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n";
    const UPGRADE: &str = "GET / HTTP/1.1\r\nHost: test\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n";
    transport_outcomes(UPGRADE)?;
    let limit = Duration::from_millis(50);
    let server = ServerProtocol::new(ServerOptions {
        write_timeout: limit, handoff_timeout: limit, ..options()
    })?;
    let cases = [
        ("partial", GET, "late", 1),
        ("buffered", GET, "late-data", 1),
        ("stream", GET, "late-data", 1),
        ("chunked", GET, "late-end", 1),
        ("head", HEAD, "late", 1),
        ("stream-head", HEAD, "late", 1),
        ("continue", POST, "late", 0),
        ("rejection", "GET / HTTP/1.1\r\n\r\n", "late", 0),
        ("connect", CONNECT, "late", 1),
        ("upgrade", UPGRADE, "late-flush", 1),
        ("continue", POST, "flush", 0),
        ("continue", POST, "late-flush", 0),
        ("buffered", GET, "flush", 1),
        ("stream", GET, "late-flush", 1),
        ("chunked", GET, "flush", 1),
        ("head", HEAD, "late-flush", 1),
        ("rejection", "GET / HTTP/1.1\r\n\r\n", "flush", 0),
        ("pieces", GET, "late-end", 1),
        ("pieces", GET, "flush", 1),
        ("retry", GET, "interrupt", 1),
    ];
    for (case, request, mode, expected_calls) in cases {
        let success = case == "retry";
        let mut hex = Vec::new();
        emit(&mut hex, request.as_bytes())?;
        if !success { emit(&mut hex, GET.as_bytes())?; }
        let trace = Trace {
            delayed: limit,
            write_width: matches!(case, "partial" | "retry").then_some(7),
            ..Trace::default()
        };
        trace.write_fault.set(Some(mode));
        let events = Arc::new(Mutex::new(Observations::default()));
        let peer = Transport {
            stream: trace.peer(4096, std::str::from_utf8(&hex).unwrap(), false)?,
            trace: &trace, mode, events: events.clone()
        };
        let mut calls = 0;
        let result = server.serve_transport(peer, |_| {
            calls += 1;
            assert_eq!(calls, 1, "unexpected successor in {case}");
            match case {
                "stream" => Response::stream(200, Some(3), |body| body.write(b"abc")),
                "chunked" => Response::stream(200, None, |body| body.write(b"abc")),
                "pieces" => {
                    // The end comes on its own, so there is a turn between two writes.
                    let mut last = false;
                    Response::pieces(200, None, move |piece| {
                        if !last { piece.extend_from_slice(b"abc"); }
                        last = !last;
                        Ok(last)
                    })
                }
                "stream-head" => Response::stream(200, Some(3), |_| panic!("HEAD producer ran")),
                "connect" => Response::accept_tunnel(|_| panic!("late CONNECT")),
                "upgrade" => Response::accept_upgrade(|_| panic!("late flush")),
                _ => Response::new(200, b"abc".to_vec()),
            }
        });
        assert_eq!(result.is_some(), success, "{case}");
        assert_eq!(calls, expected_calls, "{case}");
        if matches!(mode, "flush" | "late-flush") { assert_eq!(trace.flushes.get(), 1, "{case}"); }
        assert!(trace.dropped.get());
        let sent = trace.sent.borrow();
        let log = events.lock().unwrap();
        assert!(!log.waits.is_empty() && log.waits[0] <= limit);
        assert!(log.waits.windows(2).all(|pair| pair[1] <= pair[0]), "{case}");
        match case {
            "partial" => assert_eq!(&*sent, b"HTTP/1."),
            "continue" => assert_eq!(&*sent, b"HTTP/1.1 100 Continue\r\n\r\n"),
            "rejection" => assert!(sent.starts_with(b"HTTP/1.1 400 ")),
            "connect" => assert_eq!(trace.flushes.get(), 0),
            "upgrade" => assert_eq!(trace.flushes.get(), 1),
            "head" | "stream-head" => assert!(sent.ends_with(b"\r\n\r\n")),
            "chunked" | "pieces" => assert!(sent.ends_with(b"3\r\nabc\r\n0\r\n\r\n")),
            "retry" => {
                assert!(sent.ends_with(b"\r\n\r\nabc"));
                assert_eq!(log.waits.len(), (sent.len() - 3).div_ceil(7) + 3);
                assert!(log.waits.last() < log.waits.first());
            }
            _ => assert!(sent.ends_with(b"\r\n\r\nabc")),
        }
    }
    println!("{} server write budget checks passed", cases.len());
    vectored_writes()
}

// Keep Transport's default scalar fallback under test above. This adapter
// accepts a prefix of the whole vector, even across two slice boundaries.
struct VectorPeer<'a> {
    inner: Transport<'a>,
    first: usize,
    second: &'static str,
    calls: &'a Cell<usize>,
}

impl Read for VectorPeer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.inner.read(dst) }
}

impl TimedRead for VectorPeer<'_> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { self.inner.read_timeout(timeout) }
}

impl ServerTransport for VectorPeer<'_> {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> { self.inner.write_timeout(timeout) }
}

impl Write for VectorPeer<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.inner.write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.inner.flush() }

    fn write_vectored(&mut self, parts: &[IoSlice<'_>]) -> io::Result<usize> {
        let call = self.calls.get() + 1;
        self.calls.set(call);
        let mut bytes = Vec::new();
        for part in parts { bytes.extend_from_slice(part); }
        if call == 1 {
            assert_eq!(&parts[1][..], b"0123456789abcdef");
            bytes.truncate(self.first);
        }
        if call == 2 { self.inner.trace.write_fault.set(Some(self.second)); }
        let result = self.inner.write(&bytes);
        self.inner.trace.write_fault.set(None);
        result
    }
}

// #385. RFC 9112 §§7.1 and 8 describe an incomplete chunked response.
// BrokenPipe on further producer writes is the library's local contract.
fn retry_after_failure(out: &mut http11::ResponseBody<'_>, events: &Mutex<Observations>,
                       first: io::ErrorKind, fault: &str, data_first: bool) {
    use io::ErrorKind::{BrokenPipe, TimedOut, WriteZero};
    let activity = || {
        let log = events.lock().unwrap();
        (log.output_calls, log.waits.len())
    };
    let before = activity();
    // Record the argument of each actual write. A schedule label alone
    // cannot tell us if both tests accidentally ran the same order.
    let mut attempt = |bytes: &[u8]| (bytes.is_empty(), out.write(bytes).err().map(|e| e.kind()));
    let attempts = if data_first {
        [attempt(b"again"), attempt(b"")]
    } else {
        [attempt(b""), attempt(b"again")]
    };
    let (order, empty, data) = match attempts {
        [(true, empty), (false, data)] => ("empty", empty, data),
        [(false, data), (true, empty)] => ("data", empty, data),
        _ => panic!("expected one empty retry and one data retry"),
    };
    assert_eq!(order == "data", data_first, "wrong retry order");
    let extra = activity() != before;
    let code = match first { WriteZero => 1, TimedOut => 2, _ => panic!("unexpected error {first:?}") };
    println!("writer-retry {fault} {order} {code} {} {} {}", u8::from(empty.is_none()),
             u8::from(data.is_none()), u8::from(extra));
    assert_eq!(first, if fault == "zero" { WriteZero } else { TimedOut });
    assert_eq!(empty, Some(BrokenPipe), "empty retry after {fault}");
    assert_eq!(data, Some(BrokenPipe), "data retry after {fault}");
    assert!(!extra, "retry touched transport after {fault}");
}

fn vectored_writes() -> io::Result<()> {
    const GET: &[u8] = b"GET / HTTP/1.1\r\nHost: test\r\nConnection: TE\r\nTE: trailers\r\n\r\n";
    const NEXT: &[u8] = b"GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
    const STATUS: &str = "HTTP/1.1 200 OK\r\nDate: ";
    const CHUNK: &str = "10\r\n0123456789abcdef\r\n";
    const TAIL: &str = "0\r\nX-End: ok\r\n\r\n";
    let headers = "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n";
    let fixed = "Content-Length: 16\r\n\r\n0123456789abcdef";
    let chunked = format!("{headers}{CHUNK}{TAIL}");
    let skip = STATUS.len() + 29 + 2; // Skip only the changing IMF-fixdate and CRLF.
    let mut hex = Vec::new();
    emit(&mut hex, GET)?;
    emit(&mut hex, NEXT)?;
    let mut schedules = 0;
    for kind in ["fixed", "trailers", "stream", "stream-data-first"] {
        let data_first = kind == "stream-data-first";
        let stream = kind == "stream" || data_first;
        let expected = if kind == "fixed" { fixed } else { chunked.as_str() };
        let size = if stream { CHUNK.len() } else { skip + expected.len() };
        // Every possible first positive write, then three faults on the
        // last byte. A failed producer must never release the final chunk.
        let faults = ["interrupt", "zero", "late"].map(|fault| (size - 1, fault));
        for (first, second) in (1..=size).map(|n| (n, "ok")).chain(faults) {
            if data_first && !matches!(second, "zero" | "late") { continue; }
            let timeout = if second == "late" { Duration::from_millis(50) } else { Duration::from_secs(5) };
            let metrics = Arc::new(ServerMetrics::new());
            let observer: Arc<dyn ExchangeObserver> = metrics.clone();
            let server = ServerProtocol::new(ServerOptions {
                write_timeout: timeout, observer: Some(observer), ..options()
            })?;
            let trace = Trace { delayed: timeout, ..Trace::default() };
            let calls = Cell::new(0);
            let events = Arc::new(Mutex::new(Observations::default()));
            let inner = Transport {
                stream: trace.peer(4096, std::str::from_utf8(&hex).unwrap(), false)?,
                trace: &trace, mode: "vector", events: events.clone(),
            };
            let peer = VectorPeer { inner, first, second, calls: &calls };
            let mut handled = 0;
            let result = server.serve_transport(peer, |request| {
                handled += 1;
                // Empty fixed successors must not consume a vector call.
                if request.path() == "/next" { return Response::new(200, Vec::new()); }
                let mut res = if stream {
                    let log = events.clone();
                    Response::stream(200, None, move |out| {
                        out.write(b"")?;
                        let written = out.write(b"0123456789abcdef");
                        if matches!(second, "zero" | "late") {
                            retry_after_failure(out, &log, written.unwrap_err().kind(), second, data_first);
                        } else {
                            written?;
                        }
                        // The callback cannot erase a failed write by returning success.
                        Ok(())
                    })
                } else {
                    Response::new(200, b"0123456789abcdef".to_vec())
                };
                if kind != "fixed" { res.trailers.push(("X-End".to_owned(), b"ok".to_vec())); }
                res
            });
            let ok = matches!(second, "ok" | "interrupt");
            if stream && !ok {
                use ExchangeOutcome::{ResponseTimeout, TransportFailed};
                let expected = if second == "zero" { TransportFailed } else { ResponseTimeout };
                let tail = trace.sent.borrow().ends_with(TAIL.as_bytes());
                let transport = metrics.count(TransportFailed);
                let timeout = metrics.count(ResponseTimeout);
                let order = if data_first { "data" } else { "empty" };
                println!("writer-end {second} {order} {} {} {transport} {timeout}", u8::from(tail), handled - 1);
                // One head write and two vector attempts. Returning from
                // the callback must not even rearm the transport timeout.
                let log = events.lock().unwrap();
                assert_eq!(log.output_calls, 1 + calls.get());
                assert_eq!(log.waits.len(), log.output_calls);
                for outcome in ExchangeOutcome::ALL {
                    assert_eq!(metrics.count(outcome), u64::from(outcome == expected), "{second} {outcome:?}");
                }
                assert_eq!(trace.flushes.get(), 0, "flush after {second}");
            }
            assert_eq!(result.is_some(), ok, "{kind} {first} {second}");
            assert_eq!(handled, if ok { 2 } else { 1 });
            assert_eq!(calls.get(), if first == size { 1 } else if second == "interrupt" { 3 } else { 2 });
            let sent = trace.sent.borrow();
            assert!(sent.starts_with(STATUS.as_bytes()));
            let rest = &sent[skip..];
            if ok {
                assert!(rest.starts_with(expected.as_bytes()));
                let next = &rest[expected.len()..];
                assert!(next.starts_with(STATUS.as_bytes()));
                assert_eq!(&next[skip..], b"Connection: close\r\nContent-Length: 0\r\n\r\n");
            } else {
                let end = expected.len() - if stream { TAIL.len() } else { 0 };
                assert_eq!(rest, &expected.as_bytes()[..end - usize::from(second == "zero")]);
            }
            let log = events.lock().unwrap();
            let waits = &log.waits[..calls.get() + usize::from(stream)];
            assert!(waits.windows(2).all(|pair| pair[1] <= pair[0]));
            schedules += 1;
        }
    }
    println!("{schedules} vectored response write schedules passed");
    Ok(())
}

fn preflight() -> io::Result<()> {
    for protocol in ["", "/1", "chat/", "chat/1/2", "chat,other", "chat\r\n"] {
        assert!(ServerProtocol::new(ServerOptions {
            upgrade_protocol: Some(protocol.to_owned()), ..options()
        }).is_err());
    }
    assert!(ServerProtocol::new(ServerOptions {
        tunnel_authority: Some("no-port".to_owned()), ..options()
    }).is_err());
    let unexpected = |_: &mut dyn ServerHandoff| -> io::Result<()> { panic!("unexpected callback") };
    let mut bad_body = Response::accept_tunnel(unexpected);
    bad_body.body.push(42);
    let mut bad_field = Response::accept_tunnel(unexpected);
    bad_field.headers.push(("Content-Length".to_owned(), b"0".to_vec()));
    let mut bad_tail = Response::accept_tunnel(unexpected);
    bad_tail.trailers.push(("X-Note".to_owned(), Vec::new()));
    let mut bad_status = Response::accept_tunnel(unexpected);
    bad_status.status = 101;
    let server = ServerProtocol::new(options())?;
    let head = b"CONNECT origin.test:443 HTTP/1.1\r\nHost: origin.test:443\r\n\r\n";
    let mut hex = Vec::new();
    for byte in head { write!(hex, "{byte:02x}")?; }
    for response in [bad_body, bad_field, bad_tail, bad_status, Response::accept_upgrade(unexpected),
                     Response::new(200, Vec::new())] {
        let trace = Trace::default();
        let peer = Transport { stream: trace.peer(1, std::str::from_utf8(&hex).unwrap(), false)?,
            trace: &trace, mode: "accept", events: Arc::default() };
        let mut once = Some(response);
        server.serve_transport(peer, |_| once.take().unwrap()).ok_or(io::ErrorKind::Other)?;
        assert!(trace.sent.borrow().starts_with(b"HTTP/1.1 500 "));
        assert!(trace.dropped.get());
    }
    Ok(())
}

fn emit(out: &mut impl Write, data: &[u8]) -> io::Result<()> {
    if data.is_empty() { write!(out, "-")?; }
    for byte in data { write!(out, "{byte:02x}")?; }
    Ok(())
}

pub fn run() -> io::Result<()> {
    preflight()?;
    let server = ServerProtocol::new(options())?;
    let mut out = io::stdout();
    for line in io::stdin().lock().lines() {
        let row = line?;
        let mut fields = row.split_ascii_whitespace();
        let mode = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let width = fields.next().and_then(|n| n.parse().ok()).ok_or(io::ErrorKind::InvalidInput)?;
        let hex = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        if fields.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }

        let trace = Trace::default();
        let events = Arc::new(Mutex::new(Observations::default()));
        let peer = Transport { stream: trace.peer(width, hex, false)?, trace: &trace, mode, events: events.clone() };
        let mut calls = 0;
        let result = server.serve_transport(peer, |request| {
            calls += 1;
            let tunnel = request.method == "CONNECT";
            if mode == "decline" || (!tunnel && request.upgrade_protocol.is_none()) {
                return Response::new(403, Vec::new());
            }
            let shared = events.clone();
            let fail = mode == "owner-error";
            let owner = move |channel: &mut dyn ServerHandoff| -> io::Result<()> {
                {
                    let mut log = shared.lock().unwrap();
                    assert!(log.entry.is_none());
                    log.entry = Some((log.fetched, log.flushed));
                }
                if fail { return Err(io::ErrorKind::Other.into()); }
                assert_eq!(channel.read(&mut [])?, 0);
                channel.write_all(&[0, 255])?;
                channel.flush()?;
                let mut buf = [0; 3];
                loop {
                    let n = channel.read(&mut buf)?;
                    if n == 0 { break; }
                    shared.lock().unwrap().payload.extend_from_slice(&buf[..n]);
                }
                Ok(())
            };
            let mut response = if tunnel { Response::accept_tunnel(owner) } else { Response::accept_upgrade(owner) };
            response.headers.push(("X-Accept".to_owned(), b"yes".to_vec()));
            response
        });
        assert_eq!(result.is_none(), mode.ends_with("-error"));
        assert!(trace.dropped.get());
        let log = events.lock().unwrap();
        match log.entry {
            Some((n, flushed)) => write!(out, "{calls} 1 {n} {flushed} ")?,
            None => write!(out, "{calls} 0 -1 0 ")?,
        }
        emit(&mut out, &log.payload)?;
        write!(out, " ")?;
        emit(&mut out, &trace.sent.borrow())?;
        writeln!(out)?;
    }
    Ok(())
}

fn echo(channel: &mut dyn ServerHandoff) -> io::Result<()> {
    let mut buffer = [0; 8192];
    loop {
        let n = channel.read(&mut buffer)?;
        if n == 0 { return Ok(()); }
        channel.write_all(&buffer[..n])?;
        channel.flush()?;
    }
}

pub fn listen(port: &str) -> io::Result<()> {
    let options = ServerOptions {
        tunnel_authority: Some(format!("localhost:{port}")),
        upgrade_protocol: Some("fixture/1".to_owned()),
        ..ServerOptions::default()
    };
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(|request| {
        if request.method == "CONNECT" { Response::accept_tunnel(echo) }
        else if request.path() == "/handoff" && request.upgrade_protocol.is_some() { Response::accept_upgrade(echo) }
        else { Response::new(404, Vec::new()) }
    })
}

// RFC 9110 §7.8. An offer visible to a streaming handler is provisional.
// HTTP still owns every byte through the end of the trailer section.
fn upload_options() -> ServerOptions {
    ServerOptions {
        upgrade_methods: vec!["GET".to_owned(), "POST".to_owned()],
        allow_upgrade_with_body: true,
        max_body_bytes: 3,
        ..options()
    }
}

pub fn upload_tcp(mode: &str) -> io::Result<()> {
    let listener = std::net::TcpListener::bind("127.0.0.1:0")?;
    println!("{}", listener.local_addr()?.port());
    io::stdout().flush()?;
    let (socket, _) = listener.accept()?;
    let server = ServerProtocol::new(upload_options())?;
    let decide = |req: http11::Request| match req.path() {
        "/next" => Response::new(204, Vec::new()),
        "/decline" => Response::new(403, Vec::new()),
        _ => Response::accept_upgrade(echo),
    };
    let result = match mode {
        "buffer" => server.serve_transport(socket, decide),
        "stream" => server.serve_transport_streaming(socket, |req, body| {
            if req.path() == "/partial" { body.read_exact(&mut [0]).unwrap(); }
            else { let _ = body.drain(); }
            decide(req)
        }),
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    result.ok_or_else(|| io::ErrorKind::Other.into())
}

const GRANT: &[u8] = b"HTTP/1.1 100 Continue\r\n\r\n";
const SWITCH: &[u8] = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n";
const NEXT: &[u8] = b"GET /next HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";

fn upload_case(stream: bool, chunked: bool, mode: &str, status: usize) -> io::Result<usize> {
    let mut config = upload_options();
    match mode {
        "custom" => config.upgrade_methods = vec!["Sync-Now".to_owned()],
        "method-only" => config.allow_upgrade_with_body = false,
        "body-only" => config.upgrade_methods = vec!["GET".to_owned()],
        "last-request" => config.max_requests = 1,
        "quota" => config.max_body_bytes = 2,
        _ => {}
    }
    let server = ServerProtocol::new(config)?;
    let method = match mode { "case" => "post", "custom" => "Sync-Now", _ => "POST" };
    let connection = if mode == "close" { "Upgrade, close" } else { "Upgrade" };
    let (framing, data) = if mode == "empty-chunks" {
        ("Transfer-Encoding: chunked\r\nTrailer: X-End", "0\r\nX-End: yes\r\n\r\n")
    } else if chunked {
        ("Transfer-Encoding: chunked\r\nTrailer: X-End", "1\r\na\r\n2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n")
    } else if mode == "zero" {
        ("Content-Length: 0", "")
    } else {
        ("Content-Length: 3", "abc")
    };
    let expect = if mode == "eager" { "" } else { "Expect: 100-continue\r\n" };
    let head = format!("{method} /upgrade HTTP/1.1\r\nHost: test\r\nConnection: {connection}\r\nUpgrade: ChAt/Ab\r\n{framing}\r\n{expect}\r\n");
    let mut wire = head.into_bytes();
    wire.extend_from_slice(data.as_bytes());
    if mode == "truncated" { wire.pop(); }
    else {
        wire.extend_from_slice(NEXT);
        if status == 101 { wire.extend_from_slice(&[0, 255]); }
    }
    let mut hex = Vec::new();
    emit(&mut hex, &wire)?;
    let grant = mode != "eager" && mode != "zero" && !(mode == "quota" && !chunked);
    let start = if grant { GRANT.len() } else { 0 };
    let success = status == 101 && mode != "switch-error";
    let expected_calls = if mode == "flush-error" || status == 400 && !stream
        || status == 413 && !(stream && chunked) { 0 } else if status == 403 { 2 } else { 1 };
    // Sweep every possible first read boundary, including full read-ahead.
    for width in 1..=wire.len() {
        let trace = Trace::default();
        let events = Arc::new(Mutex::new(Observations::default()));
        let peer = Transport { stream: trace.peer(width, std::str::from_utf8(&hex).unwrap(), false)?,
            trace: &trace, mode, events: events.clone() };
        let mut calls = 0;
        let mut handle = |req: http11::Request| {
            calls += 1;
            if req.path() == "/next" {
                assert_eq!(status, 403);
                return Response::new(204, Vec::new());
            }
            assert_eq!(events.lock().unwrap().flushed, start);
            let candidate = !matches!(mode, "method-only" | "body-only" | "case" | "last-request" | "close" | "zero");
            assert_eq!(req.upgrade_protocol.as_deref(), if candidate { Some("chat/Ab") } else { None });
            if !stream {
                assert_eq!(req.body, if mode == "zero" || mode == "empty-chunks" { &b""[..] } else { &b"abc"[..] });
                assert_eq!(req.trailers.len(), usize::from(chunked));
            }
            if mode == "decline" { return Response::new(403, Vec::new()); }
            let shared = events.clone();
            Response::accept_upgrade(move |channel| {
                assert!(success, "unexpected protocol owner");
                {
                    let mut log = shared.lock().unwrap();
                    assert_eq!(log.flushed, start + SWITCH.len());
                    log.entry = Some((log.fetched, log.flushed));
                }
                echo(channel)
            })
        };
        let result = if stream {
            server.serve_transport_streaming(peer, |req, input| {
                if req.path() != "/next" {
                    match mode {
                        "partial" => input.read_exact(&mut [0]).unwrap(),
                        "last-data" => input.read_exact(&mut [0; 3]).unwrap(),
                        "quota" | "truncated" => assert!(input.drain().is_err()),
                        _ => {
                            input.drain().unwrap();
                            assert_eq!(input.trailers().unwrap().len(), usize::from(chunked));
                        }
                    }
                }
                handle(req)
            })
        } else { server.serve_transport(peer, handle) };
        assert_eq!(result.is_none(), mode.ends_with("-error"), "{mode} {width}");
        assert_eq!(calls, expected_calls, "{mode} {width}");
        assert_eq!(events.lock().unwrap().entry.is_some(), success);
        let sent = trace.sent.borrow();
        if grant { assert!(sent.starts_with(GRANT)); }
        let reply = &sent[start..];
        if mode == "flush-error" { assert!(reply.is_empty()); }
        else if status == 101 {
            assert!(reply.starts_with(SWITCH));
            let suffix = &reply[SWITCH.len()..];
            if success {
                assert_eq!(&suffix[..NEXT.len()], NEXT);
                assert_eq!(&suffix[NEXT.len()..], &[0, 255]);
            } else { assert!(suffix.is_empty()); }
        } else {
            let text = std::str::from_utf8(reply).unwrap();
            assert!(text.starts_with(&format!("HTTP/1.1 {status} ")), "{mode} {width} {text}");
            assert_eq!(text.contains("HTTP/1.1 204 "), status == 403);
            assert!(text.contains("Connection: close\r\n"));
        }
    }
    Ok(wire.len())
}

pub fn uploads() -> io::Result<()> {
    for methods in [Vec::new(), vec![String::new()], vec!["CONNECT".to_owned()], vec!["bad method".to_owned()],
                    vec!["a".repeat(8182)]] {
        assert!(ServerProtocol::new(ServerOptions { upgrade_methods: methods, ..upload_options() }).is_err());
    }
    // The longest method that leaves room for " / HTTP/1.1" on the start line.
    ServerProtocol::new(ServerOptions { upgrade_methods: vec!["a".repeat(8181)], ..upload_options() })?;
    let mut schedules = 0;
    for stream in [false, true] {
        for chunked in [false, true] {
            for (mode, status) in [("accept", 101), ("custom", 101), ("eager", 101), ("decline", 403), ("quota", 413),
                                   ("truncated", 400), ("flush-error", 0), ("switch-error", 101)] {
                schedules += upload_case(stream, chunked, mode, status)?;
            }
        }
        schedules += upload_case(stream, true, "empty-chunks", 101)?;
        for mode in ["case", "last-request", "close", "method-only", "body-only", "zero"] {
            schedules += upload_case(stream, false, mode, 500)?;
        }
    }
    schedules += upload_case(true, false, "partial", 500)?;
    schedules += upload_case(true, false, "last-data", 101)?;
    schedules += upload_case(true, true, "last-data", 500)?;
    println!("{schedules} upload Upgrade read schedules passed");
    Ok(())
}
