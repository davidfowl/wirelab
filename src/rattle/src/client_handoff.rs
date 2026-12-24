//! A successful handshake transfers the reader, including its unread suffix.
use crate::{connection, message, phase, target, ClientOptions, ClientTransport, Fields, Response};
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::TcpStream;

/// The sole reader for the new protocol. Dropping this value drops its
/// transport. A separately acquired writer must also be dropped by its owner.
pub struct ClientHandoff<T = TcpStream> {
    pub status: usize,
    pub headers: Fields,
    reader: BufReader<T>,
}

// A cloned TCP socket also implements Read. Do not expose that capability:
// bypassing the BufReader could reorder the first bytes of the new protocol.
pub struct HandoffWriter<W>(W);

impl<W: Write> Write for HandoffWriter<W> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.0.flush() }
}

impl<T: ClientTransport> ClientHandoff<T> {
    /// Acquire a write handle for concurrent sending without bypassing read-ahead.
    pub fn writer(&self) -> io::Result<HandoffWriter<T::Writer>> {
        self.reader.get_ref().upload_writer().map(HandoffWriter)
    }

    pub fn shutdown_write(&self) -> io::Result<()> { self.reader.get_ref().shutdown_write() }
}

impl<T: Read> Read for ClientHandoff<T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        self.reader.read(dst)
    }
}

impl<T: Read> BufRead for ClientHandoff<T> {
    fn fill_buf(&mut self) -> io::Result<&[u8]> { self.reader.fill_buf() }
    fn consume(&mut self, count: usize) { self.reader.consume(count); }
}

impl<T: Write> Write for ClientHandoff<T> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.reader.get_mut().write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.reader.get_mut().flush() }
}

pub(super) struct Handshake<'a> {
    bytes: Vec<u8>,
    protocol: Option<message::Protocol<'a>>,
}

pub(super) fn prepare<'a>(authority: &str, offer: Option<(&str, &'a str)>) -> Option<Handshake<'a>> {
    let (method, path, protocol) = match offer {
        None => ("CONNECT", authority, None),
        Some((path, value)) => {
            if !path.starts_with('/') || value.len() > message::LINE_WIRE { return None; }
            ("GET", path, Some(message::protocol(value.as_bytes())?))
        }
    };
    // RFC 9112 §§3.2.1 and 3.2.3. CONNECT needs an explicit port.
    if path.len() > message::LINE_WIRE { return None; }
    target::resolve(method, path, authority)?;
    let mut bytes = format!("{method} {path} HTTP/1.1\r\n").into_bytes();
    if bytes.len() > message::LINE_WIRE { return None; }
    Response::append_field(&mut bytes, "Host", authority.as_bytes(), 0)?;
    if let Some((_, value)) = offer {
        Response::append_field(&mut bytes, "Connection", b"Upgrade", 0)?;
        Response::append_field(&mut bytes, "Upgrade", value.as_bytes(), 0)?;
    }
    bytes.extend_from_slice(b"\r\n");
    if bytes.len() > message::SECTION { return None; }
    Some(Handshake { bytes, protocol })
}

pub(super) fn exchange<T: ClientTransport>(
    mut reader: BufReader<T>, request: Handshake<'_>, options: ClientOptions,
) -> io::Result<ClientHandoff<T>> {
    // Finish the request under one deadline before accepting the peer's
    // switch. A partial write or failed flush retires the sole reader.
    connection::write_heads(reader.get_mut(), &request.bytes, options.write_timeout)?;
    let mut phase = phase::Phase::new(&mut reader, options.read_timeout);
    let head = response(&mut phase, request.protocol, options.max_interim, options.allow_connect_close)
        .ok_or_else(|| connection::read_failure(&phase))?;
    // The last HTTP refill may have armed a nearly exhausted deadline.
    // Restore the configured per-read wait for the protocol stream.
    reader.get_ref().read_timeout(options.read_timeout)?;
    Ok(ClientHandoff { status: head.status, headers: head.fields, reader })
}

fn response<R: BufRead>(
    reader: &mut R, protocol: Option<message::Protocol<'_>>, mut remaining: usize, allow_close: bool,
) -> Option<message::Head> {
    let mut line = Vec::new();
    let tunnel = protocol.is_none();
    let method = if tunnel { "CONNECT" } else { "GET" };
    loop {
        if !message::line(reader, &mut line, message::LINE_WIRE)? { return None; }
        let h = message::read_head_with_upgrade(reader, &line, Some(method), protocol)?;
        // nginx can mark a 2xx CONNECT as closing (spec/CONNECT.md).
        // Even with compatibility enabled, a closing interim ends the attempt.
        let closing = outbound::switch_close(tunnel, h.status, h.close, allow_close) == 1;
        if h.status < 200 && h.status != 101 {
            if closing { return None; }
            remaining = remaining.checked_sub(1)?;
            continue;
        }
        // RFC 9112 §6.3. CONNECT ignores framing on 2xx. A 101 still
        // needs an explicit selection and may not carry framing fields.
        // An advertisement alone cannot switch (CVE-2024-23326).
        let framed = h.fields.iter().any(|(k, _)| k == "content-length" || k == "transfer-encoding");
        let grant = outbound::handoff(tunnel, h.status, closing, h.nominates(b"upgrade"), h.protocols, framed);
        return (grant == 1).then_some(h);
    }
}
