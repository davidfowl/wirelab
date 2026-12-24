// A transport for conformance/window.py. Only the scripted bytes and
// receive width are provided. The HTTP library owns all framing decisions.
use http11::{ClientConnection, ClientOptions, ClientRequest, ClientTransport, TimedRead};
use std::cell::{Cell, RefCell};
use std::io::{self, BufRead, Read, Write};
use std::time::Duration;

#[derive(Default)]
pub(super) struct Trace {
    pub fetched: Cell<usize>,
    pub sent: RefCell<Vec<u8>>,
    pub dropped: Cell<bool>,
    pub timeout: Cell<Duration>,
    pub ended: Cell<bool>,
    pub write_width: Option<usize>,
    pub write_cut: Option<usize>,
    pub write_wait: Cell<Duration>,
    pub write_fault: Cell<Option<&'static str>>,
    pub delayed: Duration,
    pub read_delay: Duration,
    pub flushes: Cell<usize>,
}

pub(super) struct Script<'a> {
    bytes: Vec<u8>,
    width: usize,
    trace: &'a Trace,
    fault: bool,
}

impl Trace {
    pub fn peer(&self, width: usize, hex: &str, fault: bool) -> io::Result<Script<'_>> {
        let hex = if hex == "-" { "" } else { hex };
        if width == 0 || !hex.is_ascii() || hex.len() % 2 != 0 {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let mut bytes = Vec::with_capacity(hex.len() / 2);
        for i in (0..hex.len()).step_by(2) {
            bytes.push(u8::from_str_radix(&hex[i..i+2], 16).map_err(|_| io::ErrorKind::InvalidInput)?);
        }
        Ok(Script { bytes, width, trace: self, fault })
    }
}

impl Drop for Script<'_> {
    fn drop(&mut self) { assert!(!self.trace.dropped.replace(true)); }
}

impl Read for Script<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        if !self.trace.read_delay.is_zero() { std::thread::sleep(self.trace.read_delay); }
        let start = self.trace.fetched.get();
        if start == self.bytes.len() {
            self.trace.ended.set(true);
            if self.fault { return Err(io::ErrorKind::ConnectionReset.into()); }
            return Ok(0);
        }
        let n = self.width.min(self.bytes.len() - start);
        if dst.len() < n { return Err(io::ErrorKind::InvalidInput.into()); }
        dst[..n].copy_from_slice(&self.bytes[start..start + n]);
        self.trace.fetched.set(start + n);
        Ok(n)
    }
}

impl Write for Script<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> {
        let trace = self.trace;
        let mut sent = trace.sent.borrow_mut();
        let mut n = trace.write_width.unwrap_or(src.len()).min(src.len());
        if let Some(cut) = trace.write_cut {
            if sent.len() >= cut { return Err(io::ErrorKind::BrokenPipe.into()); }
            n = n.min(cut - sent.len());
        }
        match trace.write_fault.get() {
            Some("zero") => return Ok(0),
            Some("interrupt") => {
                trace.write_fault.set(None);
                return Err(io::ErrorKind::Interrupted.into());
            }
            Some("late") => std::thread::sleep(trace.delayed),
            _ => {}
        }
        sent.extend_from_slice(&src[..n]);
        Ok(n)
    }
    fn flush(&mut self) -> io::Result<()> {
        self.trace.flushes.set(self.trace.flushes.get() + 1);
        match self.trace.write_fault.get() {
            Some("flush") => return Err(io::ErrorKind::BrokenPipe.into()),
            Some("late-flush") => std::thread::sleep(self.trace.delayed),
            _ => {}
        }
        Ok(())
    }
}

impl TimedRead for Script<'_> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.trace.timeout.set(timeout);
        Ok(())
    }
}

impl ClientTransport for Script<'_> {
    type Writer = Vec<u8>;
    fn configure(&self, wait: Duration) -> io::Result<()> {
        self.trace.write_wait.set(wait);
        Ok(())
    }
    fn write_wait(&self, wait: Duration) -> io::Result<()> {
        assert!(!wait.is_zero());
        if self.trace.flushes.get() == 0 { assert!(wait <= self.trace.write_wait.get()); }
        self.trace.write_wait.set(wait);
        Ok(())
    }
    fn try_upload(&mut self, _: &[u8]) -> io::Result<usize> { Err(io::ErrorKind::Unsupported.into()) }
    fn upload_writer(&self) -> io::Result<Vec<u8>> { Err(io::ErrorKind::Unsupported.into()) }
    fn shutdown_write(&self) -> io::Result<()> { Err(io::ErrorKind::Unsupported.into()) }
}

struct Destination<'a> {
    trace: &'a Trace,
    reject: bool,
    first: usize,
    data: Vec<u8>,
}

impl Write for Destination<'_> {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        assert!(!data.is_empty());
        if self.first == 0 { self.first = self.trace.fetched.get(); }
        if self.reject { return Err(io::ErrorKind::PermissionDenied.into()); }
        // Force short writes, even when the network supplied a whole body.
        self.data.push(data[0]);
        Ok(1)
    }
    fn flush(&mut self) -> io::Result<()> { panic!("caller owns flush") }
}

pub fn run(download: bool) -> io::Result<()> {
    let mut out = io::stdout();
    for line in io::stdin().lock().lines() {
        let row = line?;
        let mut fields = row.split_ascii_whitespace();
        let method = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let width = fields.next().and_then(|n| n.parse::<usize>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
        let hex = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let end = fields.next();
        if fields.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }
        let trace = Trace::default();
        let peer = trace.peer(width, hex, end == Some("error"))?;
        let mut client = ClientConnection::new(peer, "example.org", ClientOptions::default())?;
        let request = ClientRequest::new(method, "/1");
        let mut sink = Destination { trace: &trace, first: 0, reject: end == Some("sink"), data: Vec::new() };
        let reply = if download {
            client.download(&request, &mut sink).map(|receipt| {
                assert_eq!(receipt.bytes_written, sink.data.len());
                (receipt.status, receipt.trailers.len())
            })
        } else {
            client.send(&request).map(|response| {
                sink.data.extend_from_slice(&response.body);
                (response.status, response.trailers.len())
            })
        };
        let before = trace.sent.borrow().len();
        if before == 0 { return Err(io::ErrorKind::InvalidData.into()); }
        let state = if client.can_send() { "ready" } else {
            match client.send(&ClientRequest::new("GET", "/2")) {
                Err(e) if e.kind() == io::ErrorKind::NotConnected && !client.can_send()
                    && trace.sent.borrow().len() == before => "refused",
                _ => return Err(io::ErrorKind::InvalidData.into()),
            }
        };
        let trailers = match reply {
            Ok((status, n)) => { write!(out, "{status} ")?; n }
            Err(e) if download || trace.ended.get() => {
                if sink.reject { assert_eq!(e.kind(), io::ErrorKind::PermissionDenied); }
                write!(out, "failed ")?;
                0
            }
            Err(e) => return Err(e),
        };
        if sink.data.is_empty() { write!(out, "-")?; }
        for b in &sink.data { write!(out, "{b:02x}")?; }
        if download { write!(out, " {trailers} {}", sink.first)?; }
        write!(out, " {} {state}", trace.fetched.get())?;
        if let Some(kind) = end {
            write!(out, " {}", if trace.ended.get() { kind } else { "unread" })?;
        }
        writeln!(out)?;
    }
    Ok(())
}
