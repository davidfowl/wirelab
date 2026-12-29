//! RFC 9110 §§7.8, 9.3.6 and RFC 9112 §6.3. A protocol callback borrows
//! the only reader, including any bytes after the HTTP head.
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use crate::{date, message, phase, policy, target, ExchangeOutcome, Response, ServerOptions, TimedRead};
use std::io::{self, BufReader, Read, Write};
use std::net::TcpStream;
use std::os::fd::{AsRawFd, RawFd};
use std::time::Duration;

/// A duplex transport. Each blocking operation must honor its most recent timeout.
pub trait ServerTransport: TimedRead + Write {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()>;

    /// Opt in only for direct TCP. The returned handle must reach the
    /// same connection without bypassing buffering or encryption layers.
    fn parallel_writer(&self) -> io::Result<TcpStream> {
        Err(io::ErrorKind::Unsupported.into())
    }

    /// Opt in only for direct TCP, with the descriptor of the socket itself.
    /// The kernel then sends a file to it. Without it the server copies.
    fn direct(&self) -> Option<RawFd> { None }

    /// Release all buffered bytes within the remaining write budget.
    fn flush_with_timeout(&mut self, timeout: Duration) -> io::Result<()> {
        self.write_timeout(timeout)?;
        self.flush()
    }

    /// The server gave up on a reply that it had begun. Forget what the client
    /// has not taken and end the connection at once, if the transport can.
    fn abandon(&mut self) {}
}

impl ServerTransport for TcpStream {
    fn parallel_writer(&self) -> io::Result<TcpStream> { self.try_clone() }

    fn direct(&self) -> Option<RawFd> { Some(self.as_raw_fd()) }

    fn write_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.set_write_timeout(Some(timeout))
    }

    fn flush_with_timeout(&mut self, _timeout: Duration) -> io::Result<()> {
        // TcpStream has no user-space output buffer. Its flush cannot block,
        // so reprogramming SO_SNDTIMEO here would add a syscall per response.
        self.flush()
    }

    fn abandon(&mut self) { super::shutdown::reset(self); }
}

/// Opaque bytes after the HTTP boundary. The borrow ends with the callback.
pub trait ServerHandoff: Read + Write {}

type Owner = Box<dyn FnOnce(&mut dyn ServerHandoff) -> io::Result<()> + Send>;

pub(super) struct Switch {
    tunnel: bool,
    owner: Owner,
}

impl ServerOptions {
    pub(super) fn valid_handoff(&self) -> bool {
        self.tunnel_authority.as_deref().is_none_or(|s|
            s.len() <= message::LINE_WIRE - b"CONNECT  HTTP/1.1\r\n".len()
            && target::resolve("CONNECT", s, s).is_some())
        && !self.upgrade_methods.is_empty()
        && self.upgrade_methods.iter().all(|method| !method.is_empty() && method != "CONNECT"
            && method.len() <= message::LINE_WIRE - b" / HTTP/1.1\r\n".len()
            && method.bytes().all(message::token))
        && self.upgrade_protocol.as_deref().is_none_or(|s|
            s.len() <= message::LINE_WIRE - b"Upgrade: \r\n".len()
            && message::protocol(s.as_bytes()).is_some())
    }

    // The request parser preserves the raw Host on CONNECT. Compare it to
    // the allowlisted destination only after validating the complete head.
    pub(super) fn eligible(&self, head: &message::Head, closing: bool) -> Result<bool, &'static str> {
        let tunnel = head.method == "CONNECT";
        let destination = if tunnel {
            let authority = self.tunnel_authority.as_deref().ok_or("501 Not Implemented")?;
            if head.target != authority { return Err("403 Forbidden"); }
            head.fields.iter().any(|(k,v)| k == "host" && v == authority.as_bytes())
        } else {
            if self.upgrade_protocol.is_none() { return Ok(false); }
            false
        };
        // CVE-2024-23326, spec/HANDOFF.md. An advertisement alone grants
        // nothing. An offer may contain other layers alongside the match.
        // RFC 9110 §§7.8, 9.1. Only a real upload can receive a 100
        // before 101. The method is case-sensitive. CONNECT stays bodyless.
        let method_ok = self.upgrade_methods.contains(&head.method);
        let payload = head.size != 0 || head.mode == policy::Mode::Chunks;
        let upload = self.allow_upgrade_with_body && !tunnel && payload;
        let allowed = outbound::server_handoff(tunnel, method_ok, closing, head.expect && !upload,
            payload && !upload, destination,
            head.nominates(b"upgrade"), matches!(head.protocols, 1 | 3)) == 1;
        if tunnel && !allowed { return Err("400 Bad Request"); }
        Ok(allowed)
    }
}

impl Response {
    pub fn accept_tunnel(owner: impl FnOnce(&mut dyn ServerHandoff) -> io::Result<()> + Send + 'static) -> Self {
        Self::accept(true, Box::new(owner))
    }

    pub fn accept_upgrade(owner: impl FnOnce(&mut dyn ServerHandoff) -> io::Result<()> + Send + 'static) -> Self {
        Self::accept(false, Box::new(owner))
    }

    fn accept(tunnel: bool, owner: Owner) -> Self {
        let mut response = Self::new(if tunnel { 200 } else { 101 }, Vec::new());
        response.switch = Some(Switch { tunnel, owner });
        response
    }

    pub(super) fn switching_head(&self, closing: bool, connect: bool, protocol: Option<&str>) -> Option<Vec<u8>> {
        // RFC 9112 §§6.3, 7.1. Until the final blank line, the chunk
        // reader still owns the stream. See spec/HANDOFF.md and #67.
        let tunnel = self.switch.as_ref()?.tunnel;
        if outbound::server_ready(closing, tunnel, connect, protocol.is_some()) != 1
            || self.status != (if tunnel { 200 } else { 101 })
            || !self.body.is_empty() || !self.trailers.is_empty() || self.stream.is_some()
            || self.headers.len() > message::MAX_FIELDS - if tunnel { 1 } else { 2 } {
            return None;
        }
        let mut head = if tunnel {
            date::start("200 Connection Established")?.into_bytes()
        } else {
            let mut bytes = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\n".to_vec();
            Self::append_field(&mut bytes, "Upgrade", protocol?.as_bytes(), 0)?;
            bytes
        };
        self.append_headers(&mut head)?;
        head.extend_from_slice(b"\r\n");
        (head.len() <= message::SECTION).then_some(head)
    }
}

struct Channel<'a, T> {
    reader: &'a mut BufReader<T>,
    budget: phase::Budget,
    broken: bool,
}

impl<T: ServerTransport> ServerHandoff for Channel<'_, T> {}

impl<T: ServerTransport> Channel<'_, T> {
    // A callback may catch an I/O error and return success. Remember a
    // transport failure even if the callback later outlives its budget.
    // Interrupted is retryable. Only the shared clock establishes expiry.
    fn transfer<R>(&mut self, op: impl FnOnce(&mut BufReader<T>, Duration) -> io::Result<R>)
        -> io::Result<R> {
        let left = self.budget.wait()?;
        match op(self.reader, left) {
            Ok(value) => {
                self.budget.wait()?;
                Ok(value)
            }
            Err(error) => {
                if error.kind() != io::ErrorKind::Interrupted && self.budget.remaining() != 0 {
                    self.broken = true;
                }
                Err(error)
            }
        }
    }
}

impl<T: ServerTransport> Read for Channel<'_, T> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> {
        if bytes.is_empty() { return Ok(0); }
        self.transfer(|reader, left| {
            if reader.buffer().is_empty() { reader.get_ref().read_timeout(left)?; }
            reader.read(bytes)
        })
    }
}

impl<T: ServerTransport> Write for Channel<'_, T> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let count = self.transfer(|reader, left| {
            reader.get_ref().write_timeout(left)?;
            reader.get_mut().write(bytes)
        })?;
        // write_all turns this into WriteZero outside our wrapper.
        // A zero read is normal EOF for the protocol owner.
        if count == 0 && !bytes.is_empty() { self.broken = true; }
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.transfer(|reader, left| reader.get_mut().flush_with_timeout(left))
    }
}

impl Switch {
    pub(super) fn run<T: ServerTransport>(self, reader: &mut BufReader<T>, head: &[u8], timeout: Duration)
        -> Result<(), ExchangeOutcome> {
        // A failed write or flush may already have sent bytes. No HTTP
        // recovery or subsequent dispatch is possible from this point.
        let mut channel = Channel { reader, budget: phase::Budget::start(timeout), broken: false };
        let result = match channel.write_all(head).and_then(|_| channel.flush()) {
            Ok(()) => (self.owner)(&mut channel).map_err(|_| ExchangeOutcome::ApplicationFailed),
            Err(_) => Err(ExchangeOutcome::TransportFailed),
        };
        if channel.broken { return Err(ExchangeOutcome::TransportFailed); }
        if channel.budget.remaining() == 0 { return Err(ExchangeOutcome::HandoffTimeout); }
        result
    }
}
