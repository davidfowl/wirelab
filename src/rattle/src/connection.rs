//! One exchange or bounded request pipeline at a time on an owned transport.
use crate::{client_handoff, message, phase, shutdown, target, ClientHandoff, Fields, Response};
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use std::io::{self, BufRead, BufReader, Write};
use std::net::{Shutdown, TcpStream};
use crate::ClientUpload;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

#[derive(Clone, Copy)]
pub struct ClientOptions {
    pub continue_timeout: Duration,
    pub read_timeout: Duration,
    pub write_timeout: Duration,
    pub max_interim: usize,
    /// Interoperate with CONNECT proxies that send close on a 2xx (spec/CONNECT.md).
    /// The original HTTP connection is still consumed.
    pub allow_connect_close: bool,
    pub max_pipeline_requests: usize,
    pub max_request_body_bytes: usize,
}

impl Default for ClientOptions {
    fn default() -> Self {
        Self {
            continue_timeout: Duration::from_secs(1),
            read_timeout: Duration::from_secs(phase::BODY_SECONDS),
            write_timeout: Duration::from_secs(phase::BODY_SECONDS),
            max_interim: 16,
            allow_connect_close: false,
            max_pipeline_requests: 16,
            max_request_body_bytes: message::MAX_BODY,
        }
    }
}

/// Returned only after framing and trailers complete. The caller owns the sink.
pub struct ClientDownload {
    pub status: usize,
    pub headers: Fields,
    pub bytes_written: usize,
    pub trailers: Fields,
}

struct Delivery<'a> {
    stopped: &'a AtomicBool,
    sink: &'a mut dyn Write,
    count: usize,
    error: Option<io::Error>,
}

impl Write for Delivery<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        // Pump uses an Option for framing errors. Preserve the original
        // destination failure separately, including a short write of zero.
        if let Err(error) = self.sink.write_all(bytes) {
            let kind = error.kind();
            self.error = Some(error);
            return Err(kind.into());
        }
        self.count += bytes.len();
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> { self.sink.flush() }
}

pub struct ClientRequest<'a> {
    pub method: &'a str,
    pub target: &'a str,
    /// Cleartext HTTP through a forward proxy. Supply the origin host[:port] for this request.
    pub forward_authority: Option<&'a str>,
    pub headers: Fields,
    pub body: &'a [u8],
    pub expect_continue: bool,
    /// Send Connection: close. The client closes the connection after the
    /// final response to this request and refuses another send, whatever the
    /// response says. In a pipeline, set it on the last request only.
    pub close: bool,
}

impl<'a> ClientRequest<'a> {
    pub fn new(method: &'a str, target: &'a str) -> Self {
        Self { method, target, forward_authority: None, headers: Vec::new(), body: &[], expect_continue: false, close: false }
    }

    // The caller owns the entire uncommitted batch. An error discards it
    // before the transport is touched, even after a partially encoded field.
    pub(super) fn encode_into(&self, head: &mut Vec<u8>, authority: &str, upload: Option<&ClientUpload<'_>>,
                   limit: usize) -> Option<()> {
        let length = match upload {
            Some(source) if self.body.is_empty() => source.length,
            Some(_) => return None,
            None => Some(self.body.len()),
        };
        let content = length != Some(0);
        let method = self.method;
        let path = self.target;
        if method.is_empty() || !method.bytes().all(message::token) || method == "CONNECT"
            || method.len() > message::LINE_WIRE || path.len() > message::LINE_WIRE
            || length.unwrap_or(0) > limit
            || (content && matches!(method, "HEAD" | "GET" | "TRACE" | "DELETE" | "OPTIONS"))
        { return None; }
        if path != "*" && !target::origin(path) { return None; }
        if self.expect_continue && !content { return None; }
        let sized = upload.is_some() || content || matches!(method, "POST" | "PUT" | "PATCH");
        if self.headers.len() > message::MAX_FIELDS - 1 - sized as usize - self.expect_continue as usize - self.close as usize { return None; }
        // RFC 9112 §§3.2.2, 3.2.4. Bind Host and absolute-form to one origin.
        // An empty path lets the last proxy restore server-wide OPTIONS *.
        let form = outbound::target_form(self.forward_authority.is_some(), path == "*", method == "OPTIONS");
        let (prefix, origin, path, authority) = match (form, self.forward_authority) {
            (1, None) => ("", "", path, authority),
            (2 | 3, Some(host)) => {
                if host.len() > message::LINE_WIRE { return None; }
                target::authority(host, false)?;
                ("http://", host, if form == 3 { "" } else { path }, host)
            }
            _ => return None,
        };
        let line = method.len() + prefix.len() + origin.len() + path.len() + b"  HTTP/1.1\r\n".len();
        if line > message::LINE_WIRE { return None; }
        let base = line + authority.len() + b"Host: \r\n\r\n".len();
        if base > message::SECTION - head.len() { return None; }
        head.reserve(base);
        head.extend_from_slice(method.as_bytes());
        head.push(b' ');
        head.extend_from_slice(prefix.as_bytes());
        head.extend_from_slice(origin.as_bytes());
        head.extend_from_slice(path.as_bytes());
        head.extend_from_slice(b" HTTP/1.1\r\n");
        Response::append_field(head, "Host", authority.as_bytes(), 0)?;
        for (name, value) in &self.headers {
            if ["host", "content-length", "transfer-encoding", "connection", "te", "trailer",
                "expect", "upgrade", "keep-alive", "proxy-connection"].iter()
                .any(|owned| name.eq_ignore_ascii_case(owned)) { return None; }
            Response::append_field(head, name, value, 0)?;
        }
        if self.close {
            Response::append_field(head, "Connection", b"close", 0)?;
        }
        if self.expect_continue {
            Response::append_field(head, "Expect", b"100-continue", 0)?;
        }
        if sized {
            match length {
                Some(n) => Response::append_field(head, "Content-Length", n.to_string().as_bytes(), 0)?,
                None => Response::append_field(head, "Transfer-Encoding", b"chunked", 0)?,
            }
        }
        head.extend_from_slice(b"\r\n");
        if head.len() > message::SECTION { return None; }
        Some(())
    }
}

/// A duplex byte stream. Writes must be visible to the peer without a
/// separate flush. A concurrent writer shares the same send direction.
/// shutdown_write must interrupt it without closing the receive direction.
pub trait ClientTransport: phase::TimedRead + Write {
    type Writer: Write + Send;
    fn configure(&self, write_timeout: Duration) -> io::Result<()>;
    /// Adjust just the next blocking write or flush wait. Custom transports
    /// may reuse their configuration hook if it is safe to repeat.
    fn write_wait(&self, timeout: Duration) -> io::Result<()> { self.configure(timeout) }
    /// Try one nonblocking upload write. Return zero if it would block.
    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize>;
    fn upload_writer(&self) -> io::Result<Self::Writer>;
    /// Without waiting, say whether a read would return bytes, an error or
    /// the end of the stream. Asked before a connection carries another
    /// request. A transport that cannot tell returns false, and then only
    /// bytes already read into the client's buffer prevent reuse.
    fn unread(&self) -> io::Result<bool> { Ok(false) }
    fn shutdown_write(&self) -> io::Result<()>;
    /// On a local producer failure, wake a concurrent response read.
    /// Transports without a wakeup rely on the configured read deadline.
    fn abort_upload(_writer: &Self::Writer) {}
}

impl ClientTransport for TcpStream {
    type Writer = TcpStream;

    fn configure(&self, timeout: Duration) -> io::Result<()> {
        self.write_wait(timeout)?;
        self.set_nodelay(true)
    }

    fn write_wait(&self, timeout: Duration) -> io::Result<()> {
        self.set_write_timeout(Some(timeout))
    }

    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.set_nonblocking(true)?;
        let sent = self.write(bytes);
        self.set_nonblocking(false)?;
        match sent {
            Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted) => Ok(0),
            other => other,
        }
    }

    fn abort_upload(writer: &TcpStream) { let _ = writer.shutdown(Shutdown::Both); }
    fn upload_writer(&self) -> io::Result<TcpStream> { self.try_clone() }
    fn unread(&self) -> io::Result<bool> { shutdown::unread(self, 0) }
    fn shutdown_write(&self) -> io::Result<()> { self.shutdown(Shutdown::Write) }
}

// RFC 9112 §§9.3.1, 9.5. One local write budget covers every attempt.
// After a partial failure the peer may already have processed a prefix.
// The caller has taken the reader, so every error retires the connection.
pub(super) fn write_heads<T: ClientTransport>(socket: &mut T, mut bytes: &[u8], timeout: Duration) -> io::Result<()> {
    let budget = phase::Budget::start(timeout);
    let remaining = || -> io::Result<Duration> {
        let left = budget.remaining();
        if left == 0 { return Err(io::ErrorKind::TimedOut.into()); }
        Ok(Duration::from_nanos(left))
    };
    // The transport starts with the full timeout configured by new().
    loop {
        match socket.write(bytes) {
            Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
            Ok(n) => bytes = bytes.get(n..).ok_or(io::ErrorKind::InvalidData)?,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => {}
            Err(e) => return Err(e),
        }
        socket.write_wait(remaining()?)?;
        if bytes.is_empty() { break; }
    }
    socket.flush()?;
    // Socket timers can round up. Discard late success before response
    // processing and restore the original wait for a possible successor.
    remaining()?;
    socket.write_wait(timeout)
}

pub(super) fn valid(authority: &str, options: &ClientOptions) -> bool {
    !(authority.len() > message::LINE_WIRE - 8 || target::authority(authority, false).is_none()
        || options.read_timeout.is_zero() || options.read_timeout.as_nanos() > u64::MAX as u128
        || options.max_request_body_bytes > message::MAX_BODY
        || options.write_timeout.is_zero() || options.write_timeout.as_nanos() > u64::MAX as u128
        || options.continue_timeout.is_zero())
}

pub struct ClientConnection<T = TcpStream> {
    reader: Option<BufReader<T>>,
    authority: String,
    options: ClientOptions,
    used: bool,
}

impl<T: ClientTransport> ClientConnection<T> {
    pub fn new(socket: T, authority: &str, options: ClientOptions) -> io::Result<Self> {
        if !valid(authority, &options) { return Err(io::ErrorKind::InvalidInput.into()); }
        socket.configure(options.write_timeout)?;
        Ok(Self { reader: Some(BufReader::new(socket)), authority: authority.to_owned(), options, used: false })
    }

    // RFC 9112 §9.2. No request is outstanding here, so nothing the peer has
    // already sent can answer the next one. The reader's buffer was empty when
    // the last exchange ended, but the socket may hold more, or the end of the
    // stream (#185). Bytes still on their way cannot be seen. On an error the
    // reader is dropped, which closes the connection. Nothing was sent.
    fn take_reader(&mut self) -> io::Result<BufReader<T>> {
        let reader = self.reader.take().ok_or(io::ErrorKind::NotConnected)?;
        if self.used && reader.get_ref().unread()? {
            return Err(io::ErrorKind::ConnectionAborted.into());
        }
        self.used = true;
        Ok(reader)
    }

    pub fn can_send(&self) -> bool { self.reader.is_some() }

    /// CONNECT to the configured authority through the supplied transport.
    pub fn open_tunnel(&mut self) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(&self.authority, None))
    }

    /// Request CONNECT to an explicit host:port over this transport.
    /// RFC 9112 §3.2.3. Use the destination for both target and Host.
    /// Invalid input leaves the connection and its default authority intact.
    pub fn open_tunnel_to(&mut self, destination: &str) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(destination, None))
    }

    /// Offer one protocol with a bodyless GET to an origin-form target.
    pub fn upgrade(&mut self, target: &str, protocol: &str) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(&self.authority, Some((target, protocol))))
    }

    fn switch(&mut self, request: Option<client_handoff::Handshake<'_>>) -> io::Result<ClientHandoff<T>> {
        let request = request.ok_or(io::ErrorKind::InvalidInput)?;
        // After preflight the reader leaves HTTP permanently. Failure drops
        // it. Success transfers the very same buffer to the protocol owner.
        let reader = self.take_reader()?;
        client_handoff::exchange(reader, request, self.options)
    }

    pub fn send(&mut self, request: &ClientRequest<'_>) -> io::Result<Response> {
        let mut body = Vec::new();
        let reply = self.download(request, &mut body)?;
        Ok(Response { status: reply.status, headers: reply.headers, body, trailers: reply.trailers,
                      stream: None, switch: None, hints: None })
    }

    /// Send one bounded batch of bodyless GET, HEAD or OPTIONS requests.
    /// Deliver each complete final in order. On error the delivered prefix
    /// remains valid. Never replay an unanswered request automatically.
    pub fn pipeline(&mut self, requests: &[ClientRequest<'_>],
                    mut deliver: impl FnMut(Response) -> io::Result<()>) -> io::Result<()> {
        if requests.is_empty() || requests.len() > self.options.max_pipeline_requests {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let mut heads = Vec::new();
        for (i, request) in requests.iter().enumerate() {
            // RFC 9112 §9.6. Nothing may follow a request that says close.
            if request.close && i + 1 < requests.len() {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            if !matches!(request.method, "GET" | "HEAD" | "OPTIONS") {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            request.encode_into(&mut heads, &self.authority, None, self.options.max_request_body_bytes)
                .ok_or(io::ErrorKind::InvalidInput)?;
        }
        // Local validation leaves the transport untouched. From this point
        // only a successfully drained queue can restore the idle reader.
        let mut reader = self.take_reader()?;
        write_heads(reader.get_mut(), &heads, self.options.write_timeout)?;
        let start = Instant::now();
        for (i, request) in requests.iter().enumerate() {
            let mut options = self.options;
            options.read_timeout = options.read_timeout.saturating_sub(start.elapsed());
            if options.read_timeout.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
            let mut body = Vec::new();
            let stop = AtomicBool::new(false);
            let mut out = Delivery { stopped: &stop, sink: &mut body, count: 0, error: None };
            // RFC 9112 §9.2. The oldest method owns all interim heads
            // and its entire final, including the trailer terminator.
            let (reply, close) = read_response(&mut reader, request.method, &options, false, &mut out)?;
            deliver(Response { status: reply.status, headers: reply.headers, body,
                               trailers: reply.trailers, stream: None, switch: None, hints: None })?;
            let more = i + 1 < requests.len();
            match outbound::pipeline_action(close, more, !reader.buffer().is_empty()) {
                2 => continue,
                3 => return Err(io::ErrorKind::UnexpectedEof.into()),
                1 => {
                    // Without the reader the connection closes here.
                    if !request.close { self.reader = Some(reader); }
                    return Ok(());
                }
                _ => return Ok(()),
            }
        }
        Err(io::ErrorKind::InvalidData.into())
    }

    /// Stream decoded content, including error responses. The sink can
    /// contain a prefix on failure. Do not commit it until this returns Ok.
    pub fn download(&mut self, request: &ClientRequest<'_>, sink: &mut dyn Write) -> io::Result<ClientDownload> {
        self.transfer(request, None, sink)
    }

    /// Borrow the source through completion and stream the reply into sink.
    /// Both callbacks must bound their own waits. Do not publish sink until success.
    pub fn upload(&mut self, request: &ClientRequest<'_>, upload: ClientUpload<'_>,
                  sink: &mut dyn Write) -> io::Result<ClientDownload> {
        self.transfer(request, Some(upload), sink)
    }

    fn transfer(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>,
                sink: &mut dyn Write) -> io::Result<ClientDownload> {
        let stop = AtomicBool::new(false);
        let mut delivery = Delivery { stopped: &stop, sink, count: 0, error: None };
        let result = self.deliver(request, upload, &mut delivery);
        match delivery.error {
            Some(error) => Err(error),
            None => result,
        }
    }

    fn deliver(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>, out: &mut Delivery<'_>) -> io::Result<ClientDownload> {
        let mut head = Vec::new();
        request.encode_into(&mut head, &self.authority, upload.as_ref(), self.options.max_request_body_bytes)
            .ok_or(io::ErrorKind::InvalidInput)?;
        // Take before writing. Every failure drops the socket, including a
        // partial write, an incomplete trailer or unexpected 101 (RFC 9112 §8).
        let mut reader = self.take_reader()?;
        write_heads(reader.get_mut(), &head, self.options.write_timeout)?;
        let mut options = self.options;
        if request.expect_continue {
            if let Some(response) = wait_for_continue(&mut reader, request.method, &mut options, out)? {
                // The declared request body was never sent. Always retire.
                return Ok(response);
            }
        }
        let (response, close) = match upload {
            Some(source) if source.length != Some(0) =>
                stream_exchange(&mut reader, request, source, &options, out)?,
            _ => exchange(&mut reader, request, &options, out)?,
        };
        // RFC 9112 §9.2. With no outstanding successor, read-ahead has
        // no owner. Never assign it to a request that has yet to be sent.
        // RFC 9112 §9.6. After a request that said close nothing may follow.
        if !request.close && outbound::client_reuse(close, reader.buffer().len()) == 1 {
            self.reader = Some(reader);
        }
        Ok(response)
    }
}

// RFC 9110 §10.1.1. One silence deadline across hints. A partial head
// belongs to the normal parser until completion or the read deadline.
fn wait_for_continue<T: ClientTransport>(reader: &mut BufReader<T>, method: &str, options: &mut ClientOptions,
                                         out: &mut Delivery<'_>) -> io::Result<Option<ClientDownload>>
{
    let start = Instant::now();
    let mut line = Vec::new();
    loop {
        let elapsed = start.elapsed();
        let left = options.read_timeout.saturating_sub(elapsed);
        if left.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
        if reader.buffer().is_empty() {
            let wait = options.continue_timeout.saturating_sub(elapsed).min(left);
            if wait.is_zero() { break; }
            reader.get_ref().read_timeout(wait)?;
            match reader.fill_buf() {
                Ok([]) => return Err(io::ErrorKind::UnexpectedEof.into()),
                Ok(_) => {}
                Err(e) if matches!(e.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut
                    | io::ErrorKind::Interrupted) => continue,
                Err(e) => return Err(e),
            }
        }
        let mut phase = phase::Phase::new(reader, options.read_timeout.saturating_sub(start.elapsed()));
        let h = next_head(&mut phase, &mut line, method).ok_or_else(|| read_failure(&phase))?;
        match outbound::continue_action(h.status, options.max_interim) {
            0 => options.max_interim -= 1,
            1 => { options.max_interim -= 1; break; }
            2 => {
                let _ = reader.get_ref().shutdown_write();
                let mut content = phase::Phase::new(reader, options.read_timeout.saturating_sub(start.elapsed()));
                return finish(&mut content, h, out).map(Some).ok_or_else(|| read_failure(&content));
            }
            _ => return Err(io::ErrorKind::InvalidData.into()),
        }
    }
    options.read_timeout = options.read_timeout.saturating_sub(start.elapsed());
    if options.read_timeout.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
    Ok(None)
}

// A borrowed source may block before its first byte. Keep reading
// concurrently and join it even if parsing fails or the sink stops.
fn stream_exchange<T: ClientTransport>(reader: &mut BufReader<T>, request: &ClientRequest<'_>,
    upload: ClientUpload<'_>, options: &ClientOptions, out: &mut Delivery<'_>) -> io::Result<(ClientDownload, bool)> {
    let mut writer = reader.get_ref().upload_writer()?;
    let stop = out.stopped;
    let expect = request.expect_continue;
    std::thread::scope(|scope| {
        let sending = std::thread::Builder::new().spawn_scoped(scope, move || {
            let sent = upload.send(&mut writer, options.max_request_body_bytes, expect, stop);
            if sent.is_err() && !stop.load(Ordering::Acquire) { T::abort_upload(&writer); }
            sent
        })?;
        let reply = read_response(reader, request.method, options, true, out);
        if reply.is_err() {
            stop.store(true, Ordering::Release);
            let _ = reader.get_ref().shutdown_write();
        }
        let sent = sending.join().map_err(|_| io::ErrorKind::Other)?;
        if !stop.load(Ordering::Acquire) { sent?; }
        reply
    })
}

// Give a small body one nonblocking write. Only a short send needs a
// second worker. Resume at the exact offset accepted by the kernel.
fn exchange<T: ClientTransport>(reader: &mut BufReader<T>, request: &ClientRequest<'_>, options: &ClientOptions,
                                out: &mut Delivery<'_>) -> io::Result<(ClientDownload, bool)>
{
    let socket = reader.get_mut();
    let body = request.body;
    let offset = if body.is_empty() { 0 } else { socket.try_upload(body)? };
    if offset > body.len() { return Err(io::ErrorKind::InvalidData.into()); }
    if offset == body.len() {
        return read_response(reader, request.method, options, false, out);
    }

    let mut writer = socket.upload_writer()?;
    std::thread::scope(|scope| {
        let sending = std::thread::Builder::new().spawn_scoped(scope, move || {
            writer.write_all(&body[offset..])
        })?;
        let reply = read_response(reader, request.method, options, true, out);
        if reply.is_err() { let _ = reader.get_ref().shutdown_write(); }
        // A borrowed upload cannot outlive send, even on a parser failure.
        let sent = sending.join().map_err(|_| io::ErrorKind::Other)?;
        let (response, close) = reply?;
        if outbound::stop_upload(response.status, true) == 0 { sent?; }
        Ok((response, close))
    })
}

fn read_response<T: ClientTransport>(reader: &mut BufReader<T>, method: &str, options: &ClientOptions,
                 writing: bool, out: &mut Delivery<'_>) -> io::Result<(ClientDownload, bool)> {
    let mut phase = phase::Phase::new(reader, options.read_timeout);
    if let Some(reply) = receive(&mut phase, method, options.max_interim, writing, out) {
        return Ok(reply);
    }
    Err(read_failure(&phase))
}

// RFC 9112 §8. Incomplete inputs are terminal. Keep the transport
// error kind when the parser stops because its next read failed.
pub(super) fn read_failure<T>(phase: &phase::Phase<'_, T>) -> io::Error {
    if phase.timed_out { return io::ErrorKind::TimedOut.into(); }
    phase.read_error.unwrap_or(io::ErrorKind::InvalidData).into()
}

fn next_head<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, line: &mut Vec<u8>, method: &str) -> Option<message::Head> {
    if !message::line(reader, line, message::LINE_WIRE)? { return None; }
    message::read_head(reader, line, Some(method))
}

fn finish<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, h: message::Head,
                              out: &mut Delivery<'_>) -> Option<ClientDownload> {
    let trailers = message::download(reader, &h, out)?;
    Some(ClientDownload { status: h.status, headers: h.fields, bytes_written: out.count, trailers })
}

fn receive<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, method: &str, mut remaining: usize,
           writing: bool, out: &mut Delivery<'_>) -> Option<(ClientDownload, bool)> {
    let mut line = Vec::new();
    loop {
        let h = next_head(reader, &mut line, method)?;
        // RFC 9110 §15.2.2. An ordinary request cannot authorize a
        // protocol switch (CVE-2026-43974, evidence/SWITCHES.md).
        if h.status == 101 { return None; }
        // RFC 9112 §9.2. A 103 leaves the original method outstanding.
        if h.status < 200 {
            remaining = remaining.checked_sub(1)?;
            continue;
        }
        // RFC 9112 §9.5. The peer can wait for our FIN before releasing
        // the error body. This profile retires every concurrent 4xx/5xx.
        let refused = outbound::stop_upload(h.status, writing) == 1;
        if refused {
            out.stopped.store(true, Ordering::Release);
            let _ = reader.transport().shutdown_write();
        }
        let close = h.close || refused;
        return Some((finish(reader, h, out)?, close));
    }
}
