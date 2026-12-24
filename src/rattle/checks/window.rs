// A transport for conformance/window.py. Only the scripted bytes and
// receive width are provided. The HTTP library owns all framing decisions.
use http11::{ClientConnection, ClientOptions, ClientRequest, ClientTransport, TimedRead};
use std::cell::Cell;
use std::io::{self, BufRead, Read, Write};
use std::time::Duration;

struct Script<'a> {
    bytes: Vec<u8>,
    width: usize,
    fetched: &'a Cell<usize>,
    sent: &'a Cell<usize>,
    fault: bool,
    ended: &'a Cell<bool>,
}

impl Read for Script<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let start = self.fetched.get();
        if start == self.bytes.len() {
            self.ended.set(true);
            if self.fault { return Err(io::ErrorKind::ConnectionReset.into()); }
            return Ok(0);
        }
        let n = self.width.min(self.bytes.len() - start);
        if dst.len() < n { return Err(io::ErrorKind::InvalidInput.into()); }
        dst[..n].copy_from_slice(&self.bytes[start..start + n]);
        self.fetched.set(start + n);
        Ok(n)
    }
}

impl Write for Script<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> {
        self.sent.set(self.sent.get() + src.len());
        Ok(src.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl TimedRead for Script<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ClientTransport for Script<'_> {
    type Writer = Vec<u8>;
    fn configure(&self, _: Duration) -> io::Result<()> { Ok(()) }
    fn try_upload(&mut self, _: &[u8]) -> io::Result<usize> { Err(io::ErrorKind::Unsupported.into()) }
    fn upload_writer(&self) -> io::Result<Vec<u8>> { Err(io::ErrorKind::Unsupported.into()) }
    fn shutdown_write(&self) -> io::Result<()> { Err(io::ErrorKind::Unsupported.into()) }
}

pub fn run() -> io::Result<()> {
    let mut out = io::stdout();
    for line in io::stdin().lock().lines() {
        let row = line?;
        let mut fields = row.split_ascii_whitespace();
        let method = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let width = fields.next().and_then(|n| n.parse::<usize>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
        let hex = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let end = fields.next();
        let hex = if hex == "-" { "" } else { hex };
        if width == 0 || !hex.is_ascii() || hex.len() % 2 != 0 || fields.next().is_some() {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let mut bytes = Vec::with_capacity(hex.len() / 2);
        for i in (0..hex.len()).step_by(2) {
            bytes.push(u8::from_str_radix(&hex[i..i+2], 16).map_err(|_| io::ErrorKind::InvalidInput)?);
        }
        let fetched = Cell::new(0);
        let sent = Cell::new(0);
        let ended = Cell::new(false);
        let peer = Script {
            bytes, width, fetched: &fetched, sent: &sent,
            fault: end == Some("error"), ended: &ended,
        };
        let mut client = ClientConnection::new(peer, "example.org", ClientOptions::default())?;
        let reply = client.send(&ClientRequest::new(method, "/1"));
        let before = sent.get();
        if before == 0 { return Err(io::ErrorKind::InvalidData.into()); }
        let state = if client.can_send() { "ready" } else {
            match client.send(&ClientRequest::new("GET", "/2")) {
                Err(e) if e.kind() == io::ErrorKind::NotConnected && !client.can_send()
                    && sent.get() == before => "refused",
                _ => return Err(io::ErrorKind::InvalidData.into()),
            }
        };
        match reply {
            Ok(reply) => {
                write!(out, "{} ", reply.status)?;
                if reply.body.is_empty() { write!(out, "-")?; }
                for b in &reply.body { write!(out, "{b:02x}")?; }
            }
            Err(_) if ended.get() => write!(out, "failed -")?,
            Err(e) => return Err(e),
        }
        write!(out, " {} {state}", fetched.get())?;
        if let Some(kind) = end {
            write!(out, " {}", if ended.get() { kind } else { "unread" })?;
        }
        writeln!(out)?;
    }
    Ok(())
}
