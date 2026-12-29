//! One exchange or bounded request pipeline at a time on an owned transport.
use crate::{client_handoff, message, phase, shutdown, target, ClientHandoff, ClientHandshake, ClientHandshakeResult, Fields, Response};
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use crate::policy::Mode;
use std::io::{self, BufRead, BufReader, Read, Write};
use std::net::{Shutdown, TcpStream};
use crate::ClientUpload;
use crate::source::{Orders, Unsent};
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
    /// The most content to send in one request. The default is 16 MiB. Raise it, to
    /// at most 1 PiB, for an upload. A body in memory stays at 16 MiB or less.
    pub max_request_body_bytes: usize,
    /// The most decoded content to take in one reply. The default is 16 MiB. Raise it,
    /// to at most 1 PiB, for a reply that goes to a sink. A reply in memory stays at
    /// 16 MiB or less. `read_timeout` covers the whole reply, so a long one needs more.
    pub max_response_body_bytes: usize,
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
            max_response_body_bytes: message::MAX_BODY,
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

// A reply kept in memory can be read straight into its body.
enum Sink<'a> { Memory(&'a mut Vec<u8>), Stream(&'a mut dyn Write) }

impl Sink<'_> {
    fn borrow(&mut self) -> Sink<'_> {
        match self { Sink::Memory(body) => Sink::Memory(body), Sink::Stream(sink) => Sink::Stream(&mut **sink) }
    }
}

struct Delivery<'a> {
    stopped: &'a AtomicBool,
    sink: Sink<'a>,
    limit: usize,
    count: usize,
    error: Option<io::Error>,
    interim: Option<Interim<'a>>,
    // Stop at a final head that has content, and leave that on the connection.
    defer: bool,
    held: Option<(message::Head, phase::Budget)>,
    // Wakes a source that waits for its own peer.
    wake: Option<&'a dyn Fn()>,
    // Set at a final head that leaves the upload unfinished, if the caller takes the rest.
    paused: Option<&'a AtomicBool>,
}

impl<'a> Delivery<'a> {
    fn new(stopped: &'a AtomicBool, sink: Sink<'a>, limit: usize, interim: Option<Interim<'a>>) -> Self {
        // A reply kept in memory never gets the larger limit of a stream.
        let limit = if matches!(sink, Sink::Memory(_)) { limit.min(message::MAX_BODY) } else { limit };
        Self { stopped, sink, limit, count: 0, error: None, interim, defer: false, held: None, wake: None, paused: None }
    }
}

impl Delivery<'_> {
    // Nobody wants the rest of the upload.
    fn halt(&self) {
        self.stopped.store(true, Ordering::Release);
        if let Some(wake) = self.wake { wake(); }
    }

    // The reply can go out beside the rest of the upload.
    fn pause(&self) {
        let Some(paused) = self.paused else { return; };
        paused.store(true, Ordering::Release);
        if let Some(wake) = self.wake { wake(); }
    }

    // Keep the caller's own error, as for the sink.
    fn report(&mut self, status: usize, fields: Fields) -> Option<()> {
        let Some(interim) = self.interim else { return Some(()); };
        self.error = interim(status, fields).err();
        if self.error.is_some() { None } else { Some(()) }
    }
}

impl Write for Delivery<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        // Pump uses an Option for framing errors. Preserve the original
        // destination failure separately, including a short write of zero.
        match &mut self.sink {
            Sink::Memory(body) => body.extend_from_slice(bytes),
            Sink::Stream(sink) => if let Err(error) = sink.write_all(bytes) {
                let kind = error.kind();
                self.error = Some(error);
                return Err(kind.into());
            }
        }
        self.count += bytes.len();
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> {
        match &mut self.sink { Sink::Memory(_) => Ok(()), Sink::Stream(sink) => sink.flush() }
    }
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
    /// Called with the status and fields of each complete interim reply, such
    /// as 103 Early Hints, in order. The client waits for it before it reads
    /// on. An error fails the exchange. The fields are advice from the server
    /// and never part of the final reply.
    pub interim: Option<Interim<'a>>,
}

// RFC 9112 §§3.2, 6 and 9.6. The client alone writes Host, framing and connection fields.
pub(super) fn append_fields(head: &mut Vec<u8>, fields: &Fields) -> Option<()> {
    for (name, value) in fields {
        if ["host", "content-length", "transfer-encoding", "connection", "te", "trailer",
            "expect", "upgrade", "keep-alive", "proxy-connection"].iter()
            .any(|owned| name.eq_ignore_ascii_case(owned)) { return None; }
        Response::append_field(head, name, value, 0)?;
    }
    Some(())
}

pub type Interim<'a> = &'a dyn Fn(usize, Fields) -> io::Result<()>;

impl<'a> ClientRequest<'a> {
    pub fn new(method: &'a str, target: &'a str) -> Self {
        Self { method, target, forward_authority: None, headers: Vec::new(), body: &[], expect_continue: false, close: false, interim: None }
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
            || length.unwrap_or(0) > limit || self.body.len() > message::MAX_BODY
            || (content && matches!(method, "HEAD" | "GET" | "TRACE" | "DELETE" | "OPTIONS"))
        { return None; }
        if path != "*" && !target::origin(path) { return None; }
        if self.expect_continue && !content { return None; }
        let sized = upload.is_some() || content || matches!(method, "POST" | "PUT" | "PATCH");
        // Without chunks there is no place for a trailer (RFC 9112 §7.1.2).
        let announced = match upload.and_then(|source| source.trailers.as_ref()) {
            Some(_) if length.is_some() => return None,
            Some(trailers) => Some(trailers.announce()?),
            None => None,
        };
        if self.headers.len() > message::MAX_FIELDS - 1 - announced.is_some() as usize - sized as usize - self.expect_continue as usize - self.close as usize { return None; }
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
        append_fields(head, &self.headers)?;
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
        // RFC 9110 §6.6.2. Tell the recipient which fields to expect.
        if let Some(names) = announced { Response::append_field(head, "Trailer", names.as_bytes(), 0)?; }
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

// Up to this size a body leaves with its head, in one write.
const JOINED: usize = 8192;

// Try the head and a short body together, without waiting. Whatever does not
// fit goes the ordinary way, so the client still reads an early refusal while
// it sends. Returns how much of the body has gone.
fn write_joined<T: ClientTransport>(socket: &mut T, head: &mut Vec<u8>, body: &[u8], timeout: Duration) -> io::Result<usize> {
    let size = head.len();
    head.extend_from_slice(body);
    let sent = socket.try_upload(head)?;
    if sent > head.len() { return Err(io::ErrorKind::InvalidData.into()); }
    if sent < size { write_heads(socket, &head[sent..size], timeout)?; }
    Ok(sent.saturating_sub(size))
}

pub(super) fn valid(authority: &str, options: &ClientOptions) -> bool {
    !(authority.len() > message::LINE_WIRE - 8 || target::authority(authority, false).is_none()
        || options.read_timeout.is_zero() || options.read_timeout.as_nanos() > u64::MAX as u128
        || options.max_request_body_bytes > message::MAX_STREAM
        || options.max_response_body_bytes > message::MAX_STREAM
        || options.write_timeout.is_zero() || options.write_timeout.as_nanos() > u64::MAX as u128
        || options.continue_timeout.is_zero())
}

// A reply whose head the caller has and whose content is still to come.
struct Rest<T> {
    reader: BufReader<T>,
    head: message::Head,
    budget: phase::Budget,
    close: bool,
    // The upload has not ended.
    owed: bool,
}

pub struct ClientConnection<T = TcpStream> {
    reader: Option<BufReader<T>>,
    authority: String,
    pub(crate) options: ClientOptions,
    used: bool,
    rest: Option<Rest<T>>,
    // Its reply is over and its upload is not. Only `sent` makes it ready again.
    parked: Option<BufReader<T>>,
    // The last failure came from the caller's source, sink or callback.
    pub(crate) local: bool,
}

impl<T: ClientTransport> ClientConnection<T> {
    pub fn new(socket: T, authority: &str, options: ClientOptions) -> io::Result<Self> {
        if !valid(authority, &options) { return Err(io::ErrorKind::InvalidInput.into()); }
        socket.configure(options.write_timeout)?;
        Ok(Self { reader: Some(BufReader::new(socket)), authority: authority.to_owned(), options, used: false, rest: None, parked: None, local: false })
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

    /// Send a CONNECT or Upgrade request. Return the new stream or the peer's
    /// refusal. Invalid input leaves the connection usable. A reply that breaks
    /// framing is an error.
    pub fn handshake(&mut self, request: &ClientHandshake<'_>) -> io::Result<ClientHandshakeResult<T>> {
        let authority = request.destination.unwrap_or(&self.authority);
        let prepared = client_handoff::prepare(authority, request.offer, &request.headers);
        self.negotiate(prepared, true)
    }

    /// CONNECT to the configured authority through the supplied transport.
    pub fn open_tunnel(&mut self) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(&self.authority, None, &Vec::new()))
    }

    /// Request CONNECT to an explicit host:port over this transport.
    /// RFC 9112 §3.2.3. Use the destination for both target and Host.
    /// Invalid input leaves the connection and its default authority intact.
    pub fn open_tunnel_to(&mut self, destination: &str) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(destination, None, &Vec::new()))
    }

    /// Offer one protocol with a bodyless GET to an origin-form target.
    pub fn upgrade(&mut self, target: &str, protocol: &str) -> io::Result<ClientHandoff<T>> {
        self.switch(client_handoff::prepare(&self.authority, Some((target, protocol)), &Vec::new()))
    }

    fn switch(&mut self, request: Option<client_handoff::Handshake<'_>>) -> io::Result<ClientHandoff<T>> {
        match self.negotiate(request, false)? {
            ClientHandshakeResult::Switched(channel) => Ok(channel),
            ClientHandshakeResult::Refused(_) => Err(io::ErrorKind::InvalidData.into()),
        }
    }

    fn negotiate(&mut self, request: Option<client_handoff::Handshake<'_>>, explain: bool) -> io::Result<ClientHandshakeResult<T>> {
        let request = request.ok_or(io::ErrorKind::InvalidInput)?;
        // After preflight the reader leaves HTTP permanently. Failure drops
        // it. Success transfers the very same buffer to the protocol owner.
        let reader = self.take_reader()?;
        client_handoff::exchange(reader, request, self.options, explain)
    }

    pub fn send(&mut self, request: &ClientRequest<'_>) -> io::Result<Response> {
        let mut body = Vec::new();
        let reply = self.transfer(request, None, Sink::Memory(&mut body))?;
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
            let mut out = Delivery::new(&stop, Sink::Memory(&mut body), options.max_response_body_bytes, request.interim);
            // RFC 9112 §9.2. The oldest method owns all interim heads
            // and its entire final, including the trailer terminator.
            let read = read_response(&mut reader, request.method, &options, false, &mut out);
            if let Some(error) = out.error { return Err(error); }
            let (reply, close) = read?;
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
        self.transfer(request, None, Sink::Stream(sink))
    }

    /// Borrow the source through completion and stream the reply into sink.
    /// Both callbacks must bound their own waits. Do not publish sink until success.
    pub fn upload(&mut self, request: &ClientRequest<'_>, upload: ClientUpload<'_>,
                  sink: &mut dyn Write) -> io::Result<ClientDownload> {
        self.transfer(request, Some(upload), Sink::Stream(sink))
    }

    fn transfer(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>,
                mut sink: Sink<'_>) -> io::Result<ClientDownload> {
        let stop = AtomicBool::new(false);
        let delivery = Delivery::new(&stop, sink.borrow(), self.options.max_response_body_bytes, request.interim);
        self.settle(request, upload, delivery, &mut None)
    }

    /// Send a request and return at the head of its final reply. Content that is left
    /// stays here for `finish`, which has to come before another request. An upload has
    /// ended by then, or has been stopped because the reply is an error. `wake` is called
    /// when it is stopped, for a source that waits for something else.
    /// With `partial`, a reply with content does not wait for the upload. If that returns
    /// the rest of it, send that, then call `sent`. The connection is not ready before.
    pub(crate) fn open(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>, wake: &dyn Fn(), partial: bool)
        -> io::Result<(ClientDownload, Option<Unsent<T::Writer>>)> {
        let stop = AtomicBool::new(false);
        let pause = AtomicBool::new(false);
        let mut nowhere = io::sink();
        let mut delivery = Delivery::new(&stop, Sink::Stream(&mut nowhere), self.options.max_response_body_bytes, request.interim);
        delivery.defer = true;
        delivery.wake = Some(wake);
        if partial { delivery.paused = Some(&pause); }
        let mut unsent = None;
        let reply = self.settle(request, upload, delivery, &mut unsent)?;
        Ok((reply, unsent))
    }

    /// The length of the content that is left. None inside if only its end will tell.
    pub(crate) fn left(&self) -> Option<Option<usize>> {
        self.rest.as_ref().map(|rest| if rest.head.mode == Mode::Fixed { Some(rest.head.size) } else { None })
    }

    /// Read what `open` left. The time limit of the exchange goes on.
    pub(crate) fn finish(&mut self, sink: &mut dyn Write) -> io::Result<usize> {
        let mut rest = self.rest.take().ok_or(io::ErrorKind::NotConnected)?;
        let stop = AtomicBool::new(false);
        let mut out = Delivery::new(&stop, Sink::Stream(sink), self.options.max_response_body_bytes, None);
        let mut phase = phase::Phase::new(&mut rest.reader, Duration::ZERO);
        phase.budget = rest.budget;
        let done = finish(&mut phase, rest.head, &mut out).ok_or_else(|| read_failure(&phase));
        self.local = out.error.is_some();
        // Wake an upload that waits for the peer.
        if done.is_err() && rest.owed { let _ = rest.reader.get_ref().shutdown_write(); }
        if let Some(error) = out.error { return Err(error); }
        let done = done?;
        if outbound::client_reuse(rest.close, rest.reader.buffer().len()) == 1 {
            // RFC 9112 §9.3. Another request would go into the middle of an upload.
            if rest.owed { self.parked = Some(rest.reader); } else { self.reader = Some(rest.reader); }
        }
        Ok(done.bytes_written)
    }

    /// The upload that `open` left has ended as well.
    pub(crate) fn sent(&mut self) { self.reader = self.parked.take(); }

    fn settle(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>, mut delivery: Delivery<'_>, unsent: &mut Option<Unsent<T::Writer>>) -> io::Result<ClientDownload> {
        let source = AtomicBool::new(false);
        let result = self.deliver(request, upload, &mut delivery, &source, unsent);
        // The peer did nothing wrong if the caller's source, sink or callback failed.
        self.local = delivery.error.is_some() || source.load(Ordering::Acquire);
        match delivery.error {
            Some(error) => Err(error),
            None => result,
        }
    }

    fn deliver(&mut self, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>, out: &mut Delivery<'_>, failed: &AtomicBool, unsent: &mut Option<Unsent<T::Writer>>) -> io::Result<ClientDownload> {
        let mut head = Vec::new();
        request.encode_into(&mut head, &self.authority, upload.as_ref(), self.options.max_request_body_bytes)
            .ok_or(io::ErrorKind::InvalidInput)?;
        // Take before writing. Every failure drops the socket, including a
        // partial write, an incomplete trailer or unexpected 101 (RFC 9112 §8).
        let mut reader = self.take_reader()?;
        let offset = if upload.is_none() && !request.expect_continue && (1..=JOINED).contains(&request.body.len()) {
            write_joined(reader.get_mut(), &mut head, request.body, self.options.write_timeout)?
        } else {
            write_heads(reader.get_mut(), &head, self.options.write_timeout)?;
            0
        };
        let mut options = self.options;
        let early = if request.expect_continue { wait_for_continue(&mut reader, request.method, &mut options, out)? } else { None };
        let (response, close) = match (early, upload) {
            // The declared request body was never sent. Always retire.
            (Some(response), _) => (response, true),
            (None, Some(source)) if source.length != Some(0) =>
                stream_exchange(&mut reader, request, source, &options, out, failed, unsent)?,
            _ => exchange(&mut reader, request, offset, &options, out)?,
        };
        if let Some((head, budget)) = out.held.take() {
            self.rest = Some(Rest { reader, head, budget, close: close || request.close, owed: unsent.is_some() });
            return Ok(response);
        }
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
            grant @ (0 | 1) => {
                options.max_interim -= 1;
                out.report(h.status, h.fields).ok_or(io::ErrorKind::Other)?;
                if grant == 1 { break; }
            }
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
    upload: ClientUpload<'_>, options: &ClientOptions, out: &mut Delivery<'_>, failed: &AtomicBool, unsent: &mut Option<Unsent<T::Writer>>) -> io::Result<(ClientDownload, bool)> {
    let mut writer = reader.get_ref().upload_writer()?;
    let stop = out.stopped;
    let orders = Orders { stopped: stop, paused: out.paused };
    // A proxy learns only from the end that content in chunks is empty.
    let expect = request.expect_continue && out.paused.is_none();
    std::thread::scope(|scope| {
        let sending = std::thread::Builder::new().spawn_scoped(scope, move || {
            let sent = upload.send(&mut writer, options.max_request_body_bytes, expect, orders, failed);
            if sent.is_err() && !stop.load(Ordering::Acquire) { T::abort_upload(&writer); }
            sent.map(|rest| rest.map(|progress| Unsent { writer, progress }))
        }).map_err(|_| io::ErrorKind::Other)?;
        let reply = read_response(reader, request.method, options, true, out);
        if reply.is_err() {
            out.halt();
            let _ = reader.get_ref().shutdown_write();
        }
        let sent = sending.join().map_err(|_| io::ErrorKind::Other)?;
        if !stop.load(Ordering::Acquire) { *unsent = sent?; }
        reply
    })
}

// Give a small body one nonblocking write. Only a short send needs a
// second worker. Resume at the exact offset accepted by the kernel.
fn exchange<T: ClientTransport>(reader: &mut BufReader<T>, request: &ClientRequest<'_>, mut offset: usize,
                                options: &ClientOptions, out: &mut Delivery<'_>) -> io::Result<(ClientDownload, bool)>
{
    let socket = reader.get_mut();
    let body = request.body;
    if offset == 0 && !body.is_empty() { offset = socket.try_upload(body)?; }
    if offset > body.len() { return Err(io::ErrorKind::InvalidData.into()); }
    if offset == body.len() {
        return read_response(reader, request.method, options, false, out);
    }

    let mut writer = socket.upload_writer()?;
    std::thread::scope(|scope| {
        let sending = std::thread::Builder::new().spawn_scoped(scope, move || {
            writer.write_all(&body[offset..])
        }).map_err(|_| io::ErrorKind::Other)?;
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
    let refused = if phase.ended { io::ErrorKind::UnexpectedEof } else { io::ErrorKind::InvalidData };
    phase.read_error.unwrap_or(refused).into()
}

fn next_head<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, line: &mut Vec<u8>, method: &str) -> Option<message::Head> {
    if !message::line(reader, line, message::LINE_WIRE)? { return None; }
    message::read_head(reader, line, Some(method))
}

// The ordinary reader takes the last bytes of a long reply. It has room for
// more, so it can see a peer that sends past the end (RFC 9112 §9.2).
const LAST: usize = 4096;
// A promised length alone claims at most this much memory.
const FIRST: usize = 32 * 1024;

// How far to extend a body that holds so many bytes of its declared size. Take
// all of it once half is here, and otherwise at most double what has come.
fn extent(size: usize, filled: usize) -> usize {
    if size / 2 <= filled { size } else { size.min(filled + filled.max(FIRST)) }
}

// Read a long reply with a length straight into its body. Leave the rest,
// at most 2 * LAST bytes, to the ordinary reader and return its count.
fn read_long<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, size: usize, body: &mut Vec<u8>) -> Option<usize> {
    let ready = reader.reader.buffer().len().min(size);
    body.reserve_exact(extent(size, ready));
    body.extend_from_slice(&reader.reader.buffer()[..ready]);
    reader.consume(ready);
    let mut filled = ready;
    while size - filled > 2 * LAST {
        // Clear each byte once, however small the reads are.
        if filled == body.len() {
            let to = extent(size, filled);
            body.reserve_exact(to - filled);
            body.resize(to, 0);
        }
        let end = body.len().min(size - LAST);
        let count = reader.through_pauses(&mut |inner| inner.get_mut().read(&mut body[filled..end])).ok()?;
        if count == 0 || count > end - filled { return None; }
        filled += count;
    }
    body.truncate(filled);
    Some(size - filled)
}

fn finish<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, mut h: message::Head,
                              out: &mut Delivery<'_>) -> Option<ClientDownload> {
    // A reply that cannot be read to its end fails here, before anyone has its head.
    if out.defer && !(h.mode == Mode::Empty || h.mode == Mode::Fixed && (h.size == 0 || h.size > message::response_limit(h.status, out.limit)))
        && !h.unsupported && !h.too_large && message::response_limit(h.status, out.limit) != 0 {
        let headers = std::mem::take(&mut h.fields);
        let status = h.status;
        out.held = Some((h, reader.budget.clone()));
        out.pause();
        return Some(ClientDownload { status, headers, bytes_written: 0, trailers: Vec::new() });
    }
    if let Sink::Memory(body) = &mut out.sink
        && h.mode == Mode::Fixed && h.size > 2 * LAST && h.size <= message::response_limit(h.status, out.limit) {
        let left = read_long(reader, h.size, body)?;
        out.count = h.size - left;
        h.size = left;
    }
    let limit = out.limit;
    let trailers = message::download(reader, &h, out, limit)?;
    Some(ClientDownload { status: h.status, headers: h.fields, bytes_written: out.count, trailers })
}

// The rest of a reply whose head has been read, kept in memory.
pub(super) fn keep_reply<T: ClientTransport>(reader: &mut phase::Phase<'_, T>, h: message::Head) -> Option<Response> {
    let mut body = Vec::new();
    let stop = AtomicBool::new(false);
    let mut out = Delivery::new(&stop, Sink::Memory(&mut body), message::MAX_BODY, None);
    let reply = finish(reader, h, &mut out)?;
    Some(Response { status: reply.status, headers: reply.headers, body, trailers: reply.trailers,
                    stream: None, switch: None, hints: None })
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
            out.report(h.status, h.fields)?;
            continue;
        }
        // RFC 9112 §9.5. The peer can wait for our FIN before releasing
        // the error body. This profile retires every concurrent 4xx/5xx.
        let refused = outbound::stop_upload(h.status, writing) == 1;
        if refused {
            out.halt();
            let _ = reader.transport().shutdown_write();
        }
        let close = h.close || refused;
        return Some((finish(reader, h, out)?, close));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::{Arc, Mutex};

    // Takes so many bytes without waiting. Blocking writes always succeed.
    struct Peer { room: usize, sent: Arc<Mutex<Vec<u8>>>, reply: &'static [u8] }
    struct Rest(Arc<Mutex<Vec<u8>>>);

    impl Write for Rest {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.lock().unwrap().extend_from_slice(bytes); Ok(bytes.len()) }
        fn flush(&mut self) -> io::Result<()> { Ok(()) }
    }
    impl Write for Peer {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { Rest(self.sent.clone()).write(bytes) }
        fn flush(&mut self) -> io::Result<()> { Ok(()) }
    }
    impl Read for Peer { fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.reply.read(bytes) } }
    impl phase::TimedRead for Peer { fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) } }
    impl ClientTransport for Peer {
        type Writer = Rest;
        fn configure(&self, _: Duration) -> io::Result<()> { Ok(()) }
        fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> {
            let count = self.room.min(bytes.len());
            self.room -= count;
            self.write(&bytes[..count])
        }
        fn upload_writer(&self) -> io::Result<Rest> { Ok(Rest(self.sent.clone())) }
        fn shutdown_write(&self) -> io::Result<()> { Ok(()) }
    }

    #[test]
    fn a_short_body_continues_where_its_first_write_stopped() {
        let whole = b"POST /a HTTP/1.1\r\nHost: test\r\nContent-Length: 5\r\n\r\nhello";
        for room in 0..=whole.len() {
            let sent = Arc::new(Mutex::new(Vec::new()));
            let peer = Peer { room, sent: sent.clone(), reply: b"HTTP/1.1 204 Done\r\n\r\n" };
            let mut client = ClientConnection::new(peer, "test", ClientOptions::default()).unwrap();
            let mut request = ClientRequest::new("POST", "/a");
            request.body = b"hello";
            assert_eq!(client.send(&request).unwrap().status, 204);
            assert_eq!(*sent.lock().unwrap(), whole, "after {room} bytes");
            assert!(client.can_send());
        }
    }
}
