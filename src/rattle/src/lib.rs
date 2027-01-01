//! HTTP/1.1 API with buffered and streaming requests and responses. Routing by endpoint is optional.
pub(crate) mod admission;
pub use admission::AdmissionPressure;
pub(crate) mod capability;
pub(crate) mod endpoints;
pub use endpoints::{BorrowedRequest, EndpointBody, Endpoints};
use endpoints::{Capture, Matched};
pub(crate) mod connection;
pub(crate) mod async_pool;
pub(crate) mod connect;
pub use async_pool::{AsyncClientHosts, AsyncClientPool, ClientExchange, ClientReply, ClientResume, ClientStreams};
pub(crate) mod client_layer;
pub use client_layer::{ClientLayer, LayerState, LayeredSocket};
pub(crate) mod client_hosts;
pub use client_hosts::{ClientHosts, Connector};
pub(crate) mod client_pool;
pub use connect::{public_address, ClientConnect, ClientConnectOptions};
pub use client_pool::{ClientFault, ClientPool, ClientPoolError, ClientPoolOptions, PendingReply};
pub(crate) mod proxy;
pub use proxy::{Proxy, ProxyOptions};
pub(crate) mod duplex;
pub(crate) mod request_body;
pub use request_body::RequestBody;
pub(crate) mod source;
pub use source::{ClientTrailers, ClientUpload};
use source::trailer_name;
pub(crate) mod client_handoff;
pub use client_handoff::{ClientHandoff, ClientHandshake, ClientHandshakeResult, HandoffWriter};
pub use connection::{ClientConnection, ClientDownload, ClientOptions, ClientRequest, ClientTransport, Interim};
pub use phase::TimedRead;
pub(crate) mod codings;
pub(crate) mod date;
pub(crate) mod expectations;
pub(crate) mod file;
use file::FilePart;
pub(crate) mod extension_table;
pub(crate) mod extensions;
pub(crate) mod guard;
pub(crate) mod invitation_table;
pub(crate) mod literal_table;
pub(crate) mod message;
pub use message::HeaderSelection;
pub(crate) mod outcomes;
pub use outcomes::{ExchangeObserver, ExchangeOutcome, ListenerOutcome, ServerMetrics};
pub(crate) mod phase;
pub(crate) mod pressure;
pub(crate) mod room;
pub(crate) mod shutdown;
pub(crate) mod server_handoff;
pub use server_handoff::{ServerHandoff, ServerTransport};
pub use shutdown::{GracefulServer, ShutdownHandle, ShutdownResult};
use phase::{Phase, FAIR_REQUESTS, MAX_REQUESTS};
use request_body::Cursor;
use room::{Intake, Room, Rules};
pub(crate) mod policy;
pub(crate) mod target;
#[cfg(feature = "contracts")]
pub(crate) use upgrade as upgrade_table;
#[cfg(not(feature = "contracts"))]
pub(crate) mod upgrade_table;
pub(crate) mod version_table;
#[cfg(feature = "contracts")]
pub(crate) use chain as coding_table;
#[cfg(not(feature = "contracts"))]
pub(crate) mod coding_table;
#[cfg(feature = "contracts")]
pub(crate) use lines as line_table;
#[cfg(not(feature = "contracts"))]
pub(crate) mod line_table;

use std::cell::Cell;
use std::fs::File;
use std::io::{self, BufReader, IoSlice, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Arc;
use std::time::Duration;

#[cfg(not(feature = "contracts"))]
pub(crate) mod outbound {
    pub fn target_form(proxy: bool, star: bool, options: bool) -> u8 {
        if star && !options { 0 } else if !proxy { 1 } else if star { 3 } else { 2 }
    }

    pub fn pipeline_action(closing: bool, more: bool, buffered: bool) -> u8 {
        if more {
            if closing { 3 } else { 2 }
        } else if closing || buffered { 0 } else { 1 }
    }

    pub fn request_close(closing: bool, complete: bool) -> u8 {
        if closing || !complete { 1 } else { 0 }
    }

    pub fn duplex_end(complete: bool, reads: bool, writes: bool, produced: bool) -> u8 {
        (complete && reads && writes && produced) as u8
    }

    pub fn source_window(chunked: bool, left: usize, cap: usize) -> usize {
        if chunked && left == 0 { 1 } else { left.min(cap) }
    }

    pub fn server_handoff(tunnel: bool, get: bool, closing: bool, expect: bool, payload: bool,
                          destination: bool, nominated: bool, offered: bool) -> u8 {
        let allowed = if tunnel { destination } else { get && nominated && offered };
        (allowed && !closing && !expect && !payload) as u8
    }

    pub fn server_ready(closing: bool, tunnel: bool, connect: bool, selected: bool) -> u8 {
        (!closing && tunnel == connect && (connect || selected)) as u8
    }

    pub fn switch_close(tunnel: bool, status: usize, closing: bool, allow: bool) -> u8 {
        (closing && !(allow && tunnel && (200..300).contains(&status))) as u8
    }

    pub fn handoff(tunnel: bool, status: usize, closing: bool, nominated: bool, summary: usize, framed: bool) -> u8 {
        let eligible = if tunnel { (200..300).contains(&status) }
            else { status == 101 && nominated && summary == 1 && !framed };
        (!closing && eligible) as u8
    }

    pub fn client_reuse(closing: bool, buffered: usize) -> u8 {
        (!closing && buffered == 0) as u8
    }

    pub fn shutdown_action(active: bool, expired: bool) -> u8 {
        if expired { 2 } else { active as u8 }
    }

    pub fn stream_fits(left: usize, count: usize) -> u8 {
        (count <= left) as u8
    }

    pub fn continue_action(status: usize, remaining: usize) -> u8 {
        if status < 100 || status == 101 || status > 599 { 3 }
        else if status >= 200 { 2 }
        else if remaining == 0 { 3 }
        else if status == 100 { 1 }
        else { 0 }
    }

    pub fn stop_upload(status: usize, writing: bool) -> u8 {
        (writing && status >= 400) as u8
    }

    pub fn field_fits(name: usize, value: usize) -> u8 {
        let pair = super::message::LINE_WIRE - 4;
        (name != 0 && name <= pair && value <= pair - name) as u8
    }

    pub fn trailers(plan: u8, nominated: bool, willing: bool, supplied: bool) -> u8 {
        (plan == 3 && nominated && willing && supplied) as u8
    }

    pub fn capacity(close: bool, length: bool) -> usize {
        super::message::MAX_FIELDS - 1 - close as usize - length as usize
    }

    pub fn plan(status: usize, size: usize, head: bool) -> u8 {
        match status {
            204 | 304 if size == 0 => 1,
            205 if size == 0 => 2,
            204 | 205 | 304 => 0,
            200..=599 if head => 2,
            200..=599 => 3,
            _ => 0,
        }
    }
}

#[cfg(not(feature = "contracts"))]
pub(crate) mod declaration {
    pub fn append(dst: &mut Vec<u8>, name: &[u8]) {
        if !dst.is_empty() { dst.extend_from_slice(b", "); }
        dst.extend_from_slice(name);
    }
}

pub type Fields = Vec<(String, Vec<u8>)>;

pub struct Request {
    pub method: String,
    pub target: String,
    pub authority: String,
    /// Provisional match. A streaming handler must consume the entire
    /// request, including any trailers, before accepting the switch.
    pub upgrade_protocol: Option<String>,
    pub headers: Fields,
    pub body: Vec<u8>,
    pub trailers: Fields,
}

impl Request {
    pub fn path(&self) -> &str {
        message::request_path(&self.target)
    }
}

/// Buffered request with only declared initial headers. All selected values,
/// body bytes and trailers are owned by this message, independent of the socket.
/// The borrowed plan distinguishes a missing field from an undeclared lookup.
pub struct SelectedRequest<'a> {
    plan: &'a message::HeaderNames,
    selected: Fields,
    pub method: String,
    pub target: String,
    pub authority: String,
    pub upgrade_protocol: Option<String>,
    pub body: Vec<u8>,
    pub trailers: Fields,
}

impl<'a> SelectedRequest<'a> {
    fn new(plan: &'a message::HeaderNames, request: Request) -> Self {
        let Request { method, target, authority, upgrade_protocol, body, trailers, mut headers } = request;
        // Drop fields kept solely for protocol decisions before publication.
        headers.retain(|(name, _)| match name.as_str() {
            "connection" => plan.captures("connection"),
            "host" if method == "CONNECT" => plan.captures("host"),
            _ => true,
        });
        Self { plan, selected: headers, method, target, authority, upgrade_protocol, body, trailers }
    }

    pub fn path(&self) -> &str { message::request_path(&self.target) }

    /// All occurrences in wire order. An empty iterator means absent.
    /// Requesting a name outside the plan returns an error.
    pub fn values<'b>(&'b self, name: &'b str) -> io::Result<impl Iterator<Item = &'b [u8]> + 'b> {
        if !self.plan.declared(name) {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "header outside selection"));
        }
        Ok(self.selected.iter().filter(move |(key, _)| key.eq_ignore_ascii_case(name))
            .map(|(_, value)| value.as_slice()))
    }

    /// Move all selected occurrences in wire order without cloning the bytes.
    pub fn into_selected(self) -> Fields { self.selected }
}

// Validate and stage framing before writing any part of the response.
// Content can still be sent from the handler's original allocation.
struct Envelope {
    head: Vec<u8>,
    send_body: bool,
    end: Vec<u8>,
}

// Only the session can finish the message. A producer borrows one writer
// until it returns, including while a socket write is blocked.
type Producer = Box<dyn FnOnce(&mut ResponseBody<'_>) -> io::Result<()> + Send>;

// Non-buffered response alternatives. Only a regular stream owns a
// segment producer. Static text borrows both its payload and media type.
enum Content {
    Stream(Option<usize>, Producer),
    Pieces(Pieces),
    File(FilePart),
    Receive(Receiver),
    Duplex(DuplexProducer),
    StaticText(&'static str),
    Shared(Arc<Vec<u8>>),
}

/// Content of an upload that has arrived, for [`Response::receive`].
pub struct UploadPiece<'a> {
    /// At most 64 KiB. Empty only in the last piece.
    pub content: &'a [u8],
    /// Set in the last piece. Then the whole request has arrived and is valid.
    pub trailers: Option<&'a Fields>,
}

type Receiver = Box<dyn FnMut(UploadPiece<'_>) -> Option<Response> + Send>;

// Content that the handler makes one piece at a time (#291). It owns all it
// needs, so between two pieces the reply can wait without a worker.
struct Pieces {
    next: Box<dyn FnMut(&mut Vec<u8>) -> io::Result<bool> + Send>,
    // What the declared length still allows.
    left: Option<usize>,
    // The last chunk and any trailers, held back until the last piece.
    end: Option<Vec<u8>>,
    done: bool,
}

// The socket timeouts in nanoseconds, so that setting the same one again is
// skipped. Zero means unknown. An exchange takes them and gives them back only
// after a whole reply, so any other end forgets them.
#[derive(Clone, Copy, Default)]
struct Timers {
    read: u64,
    write: u64,
}

// spec/DUPLEX-RESPONSE.md. The producer borrows the rest of the upload and
// the response content together. Only the session can finish either one.
type DuplexProducer = Box<dyn FnOnce(&mut Duplex<'_>) -> io::Result<()> + Send>;

// RFC 8297 §2. The step after a flushed 103. It returns another hint or
// the final response, and it runs at most once.
type AfterHints = Box<dyn FnOnce() -> Response + Send>;

// RFC 9112 §§8, 9.5. Partial writes and Interrupted retries spend the
// same budget. Even a late success on the final byte must preclude reuse.
pub(crate) struct Output<'a> {
    socket: &'a mut dyn ServerTransport,
    budget: phase::Budget,
    // #436. Set once the last byte of the reply is out, even if it was late.
    whole: Option<&'a Cell<bool>>,
    // What is left of the last write. Otherwise more than any write holds.
    left: usize,
}

impl<'a> Output<'a> {
    fn new(socket: &'a mut dyn ServerTransport, timeout: Duration) -> Self {
        Self::with(socket, phase::Budget::start(timeout), None)
    }

    fn with(socket: &'a mut dyn ServerTransport, budget: phase::Budget, whole: Option<&'a Cell<bool>>) -> Self {
        Self { socket, budget, whole, left: usize::MAX }
    }

    // The next bytes are the last of the reply.
    fn last(&mut self, size: usize) { self.left = size; }

    fn took(&mut self, count: usize) {
        if self.left != usize::MAX { self.left -= count; }
        if self.left == 0 { self.hand_over(); }
    }

    fn hand_over(&self) {
        if let Some(whole) = self.whole { whole.set(true); }
    }

    fn failure(&self) -> ExchangeOutcome {
        if self.budget.remaining() == 0 { ExchangeOutcome::ResponseTimeout }
        else { ExchangeOutcome::TransportFailed }
    }

    // A short write may stop inside any slice. Keep borrowing the original
    // bytes until all three parts drain, even on a scalar-only transport.
    fn write_parts(&mut self, first: &[u8], body: &[u8], end: &[u8]) -> io::Result<()> {
        // The fixed empty response has only a head. An empty chunked
        // response still owes the zero chunk and trailers (RFC 9112 §7.1).
        if body.is_empty() && end.is_empty() { return self.write_all(first); }
        let mut parts = [IoSlice::new(first), IoSlice::new(body), IoSlice::new(end)];
        let mut pending = &mut parts[..];
        while !pending.is_empty() {
            match self.write_vectored(pending) {
                Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                Ok(n) => IoSlice::advance_slices(&mut pending, n),
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(e) => return Err(e),
            }
        }
        Ok(())
    }
}

/// A whole reply and how much of it the client has been sent. It owns its
/// bytes, so any worker can go on.
struct Reply {
    response: Response,
    envelope: Envelope,
    sent: usize,
    close: bool,
    // The handler could not go on with its content.
    failed: bool,
}

impl Reply {
    // Whether there is more to send once these parts are gone.
    fn turn(&mut self) -> io::Result<bool> {
        self.sent = 0;
        let more = self.response.turn(&mut self.envelope);
        self.failed = more.is_err();
        more
    }

    fn parts(&self) -> [&[u8]; 3] {
        if self.envelope.send_body { [&self.envelope.head, self.response.payload(), &self.envelope.end] }
        else { [&self.envelope.head, &[], &[]] }
    }

    fn size(&self) -> usize { self.parts().iter().map(|part| part.len()).sum() }

    fn file_waits(&self) -> bool { matches!(&self.response.stream, Some(Content::File(part)) if part.left > 0) }
}

impl Output<'_> {
    // Returns false if the client is slow and the connection should wait
    // without this worker. A client that keeps reading keeps it.
    // `armed` is the write timeout the transport has now, or 0.
    fn deliver(&mut self, reply: &mut Reply, slot: &room::Slot<'_>, resumed: bool, armed: &mut u64) -> io::Result<bool> {
        let mut total = reply.size();
        slot.handles(total);
        let mut patience = if resumed { 0 } else { phase::PROMPT_NANOS };
        loop {
            let from_file = reply.sent == total && reply.file_waits();
            if reply.sent == total && !from_file {
                if !reply.turn()? { break; }
                total = reply.size();
            }
            let left = self.budget.wait()?;
            let brief = patience == 0 || slot.alone();
            let wait = left.min(Duration::from_nanos(if brief { 1_000_000 } else { patience }));
            let nanos = wait.as_nanos() as u64;
            if *armed != nanos {
                *armed = 0;
                self.socket.write_timeout(wait)?;
                *armed = nanos;
            }
            let count = if from_file && let Some(Content::File(part)) = &mut reply.response.stream {
                let count = part.send(self.socket);
                reply.failed = part.broken;
                count
            } else {
                let [first, body, end] = reply.parts();
                let mut parts = [IoSlice::new(first), IoSlice::new(body), IoSlice::new(end)];
                let mut pending = &mut parts[..];
                IoSlice::advance_slices(&mut pending, reply.sent);
                match pending {
                    // The other two parts are empty until the file is gone.
                    [head, ..] if reply.file_waits() => file::send_head(self.socket, head),
                    [one] => self.socket.write(one),
                    more => self.socket.write_vectored(more),
                }
            };
            let count = match count {
                Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                Ok(count) => count,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                // The short timeout, unless the budget is gone too.
                Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => 0,
                Err(error) => return Err(error),
            };
            if !from_file { reply.sent += count; }
            let unsent = if from_file { reply.file_waits() } else { reply.sent < total };
            if !unsent && reply.response.finished(&reply.envelope) { self.hand_over(); }
            // Even a late success must preclude reuse.
            let now = self.budget.wait()?;
            patience = patience.saturating_sub(left.saturating_sub(now).as_nanos() as u64);
            if unsent && count < phase::BODY_RATE_BYTES as usize && (patience == 0 || slot.alone()) {
                if slot.holds(total) {
                    slot.part(&self.budget);
                    return Ok(false);
                }
                patience = phase::PROMPT_NANOS;
            }
        }
        self.flush()?;
        Ok(true)
    }
}

// Leave an admitted request to whichever worker its client wakes.
fn leave(slot: &room::Slot<'_>, index: usize, head: Vec<u8>, draining: bool, stage: room::Stage,
         permits: endpoints::Permits<'_>, reservation: Reservation<'_>) {
    slot.parted(index);
    let unsent = if let room::Stage::Reply(reply) = &stage { reply.size() } else { 0 };
    slot.keep_upload(room::Upload { head, draining, stage, unsent });
    endpoints::keep(permits);
    reservation.keep();
}

impl Write for Output<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.socket.write_timeout(self.budget.wait()?)?;
        let count = self.socket.write(bytes)?;
        self.took(count);
        self.budget.wait()?;
        Ok(count)
    }

    fn write_vectored(&mut self, parts: &[IoSlice<'_>]) -> io::Result<usize> {
        self.socket.write_timeout(self.budget.wait()?)?;
        let count = self.socket.write_vectored(parts)?;
        self.took(count);
        self.budget.wait()?;
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.socket.flush_with_timeout(self.budget.wait()?)?;
        self.budget.wait()?;
        Ok(())
    }
}

impl Output<'_> {
    // A closing error reply that spends the budget already running. After
    // a 103 the hints, this reply and its flush share one clock.
    fn refuse(mut self, status: &str) -> Option<()> {
        date::reject(&mut self, status)?;
        self.flush().ok()
    }
}

pub struct ResponseBody<'a> {
    output: Output<'a>,
    remaining: Option<usize>,
    chunked: bool,
    failed: Option<ExchangeOutcome>,
}

impl ResponseBody<'_> {
    /// Write one segment. The slice can be reused after this call returns.
    pub fn write(&mut self, bytes: &[u8]) -> io::Result<()> {
        // RFC 9112 §§6.3, 8. Reject the whole segment before any output.
        // Even a producer that swallows the error cannot signal success.
        if self.failed.is_some() { return Err(io::ErrorKind::BrokenPipe.into()); }
        // The producer may ignore an error, keep working and return success.
        // Record the original cause before control returns to the application.
        self.failed = Some(ExchangeOutcome::ApplicationFailed);
        let next = match self.remaining {
            Some(n) if outbound::stream_fits(n, bytes.len()) == 1 => Some(n - bytes.len()),
            Some(_) => return Err(io::ErrorKind::InvalidInput.into()),
            None => None,
        };
        if let Err(error) = self.output.budget.wait() {
            self.failed = Some(ExchangeOutcome::ResponseTimeout);
            return Err(error);
        }
        // RFC 9112 §7.1. An empty producer write cannot be a last chunk.
        if !bytes.is_empty() {
            let result = if self.chunked {
                // Two hex digits per byte of usize, followed by CRLF.
                const WIDTH: usize = usize::BITS as usize / 4 + 2;
                let mut prefix = [0u8; WIDTH];
                let mut free = &mut prefix[..];
                write!(free, "{:x}\r\n", bytes.len())?;
                let used = WIDTH - free.len();
                self.output.write_parts(&prefix[..used], bytes, b"\r\n")
            } else {
                if next == Some(0) { self.output.last(bytes.len()); }
                self.output.write_all(bytes)
            };
            if let Err(error) = result {
                self.failed = Some(self.output.failure());
                return Err(error);
            }
        }
        self.remaining = next;
        self.failed = None;
        Ok(())
    }

    fn complete(&mut self, produced: io::Result<()>, end: &[u8]) -> Result<(), ExchangeOutcome> {
        if let Some(failure) = self.failed { return Err(failure); }
        if self.output.budget.remaining() == 0 { return Err(ExchangeOutcome::ResponseTimeout); }
        if produced.is_err() || self.remaining.unwrap_or(0) != 0 {
            return Err(ExchangeOutcome::ApplicationFailed);
        }
        if !end.is_empty() { self.output.last(end.len()); }
        self.output.write_all(end).map_err(|_| self.output.failure())
    }
}

/// The rest of one upload and the content of its reply, lent to the
/// producer given to `Response::duplex`. Read with `std::io::Read`. A read
/// resumes where the streaming handler stopped and keeps its body limit.
/// Use `parallel` to finish the upload while sending a large response.
/// Ordinary reads and writes take turns on the caller's thread.
pub struct Duplex<'a> {
    input: &'a mut dyn request_body::Upload,
    // The earlier of the body deadline and a write deadline started at the
    // transfer. It covers the head, both directions and the last flush.
    budget: phase::Budget,
    late: ExchangeOutcome,
    chunked: bool,
    failed: Option<ExchangeOutcome>,
}

impl Duplex<'_> {
    pub fn content_length(&self) -> Option<usize> { self.input.length() }
    pub fn is_complete(&self) -> bool { self.input.ended() }
    /// Request trailers, once the whole upload has been read.
    pub fn trailers(&self) -> Option<&Fields> { self.input.fields() }

    /// Validate and discard the rest of the upload.
    pub fn drain(&mut self) -> io::Result<()> { self.input.finish() }

    /// Send one segment and flush it before returning, so a peer waiting
    /// for it can go on with its upload. An empty segment sends nothing.
    pub fn write(&mut self, bytes: &[u8]) -> io::Result<()> {
        // #58. A failed read retires permission for new output, even when
        // the producer catches the error and carries on.
        if self.input.broken() { return Err(io::ErrorKind::BrokenPipe.into()); }
        let mut body = ResponseBody {
            output: Output::with(self.input.socket(), self.budget.clone(), None),
            remaining: None, chunked: self.chunked, failed: self.failed,
        };
        let result = Self::segment(&mut body, bytes);
        let late = self.late;
        self.failed = body.failed.map(|cause| if cause == ExchangeOutcome::ResponseTimeout { late } else { cause });
        result
    }

    fn segment(body: &mut ResponseBody<'_>, bytes: &[u8]) -> io::Result<()> {
        let mut result = body.write(bytes);
        if result.is_ok() && !bytes.is_empty() {
            // RFC 9112 §9.5. The peer may hold back the rest of its upload
            // until this record arrives. A late or failed flush is final.
            result = body.output.flush();
            if result.is_err() { body.failed = Some(body.output.failure()); }
        }
        result
    }

    // The head, or the last chunk and trailers. Neither is chunk data.
    fn commit(&mut self, bytes: &[u8], whole: Option<&Cell<bool>>) -> Result<(), ExchangeOutcome> {
        let late = self.late;
        let mut output = Output::with(self.input.socket(), self.budget.clone(), whole);
        output.last(bytes.len());
        output.write_all(bytes).and_then(|_| output.flush()).map_err(|_| {
            if output.budget.remaining() == 0 { late } else { ExchangeOutcome::TransportFailed }
        })
    }
}

impl io::Read for Duplex<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.input.pull(dst) }
}

pub struct Response {
    stream: Option<Content>,
    switch: Option<server_handoff::Switch>,
    hints: Option<AfterHints>,
    pub status: usize,
    pub headers: Fields,
    pub body: Vec<u8>,
    /// Optional ordered metadata. See spec/RESPONSE-TRAILERS.md.
    pub trailers: Fields,
}

impl Response {
    // Replace the parts that the client has by the next piece and its framing.
    // Returns false if there is none. The first call adds to the head.
    fn turn(&mut self, envelope: &mut Envelope) -> io::Result<bool> {
        if let Some(Content::File(part)) = &mut self.stream { return part.turn(envelope); }
        let Some(Content::Pieces(pieces)) = &mut self.stream else { return Ok(false); };
        if pieces.done || !envelope.send_body { return Ok(false); }
        // RFC 9112 §7.1. Only the end of the whole reply may hold the zero chunk.
        if pieces.end.is_some() {
            envelope.head.clear();
            envelope.end.clear();
            self.body.clear();
        } else {
            pieces.end = Some(std::mem::take(&mut envelope.end));
        }
        let more = (pieces.next)(&mut self.body)?;
        let size = self.body.len();
        // An empty piece with more to come would keep a worker busy for nothing.
        if more && size == 0 { return Err(io::ErrorKind::InvalidData.into()); }
        if let Some(left) = &mut pieces.left {
            if outbound::stream_fits(*left, size) != 1 { return Err(io::ErrorKind::InvalidInput.into()); }
            *left -= size;
            if !more && *left != 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        }
        pieces.done = !more;
        let end = pieces.end.as_deref().unwrap_or(&[]);
        if !end.is_empty() && size != 0 {
            write!(envelope.head, "{size:x}\r\n")?;
            envelope.end.extend_from_slice(b"\r\n");
        }
        if !more { envelope.end.extend_from_slice(end); }
        Ok(true)
    }

    // Whether nothing follows the parts at hand.
    fn finished(&self, envelope: &Envelope) -> bool {
        !envelope.send_body || match &self.stream {
            Some(Content::File(part)) => part.finished(),
            Some(Content::Pieces(pieces)) => pieces.done,
            _ => true,
        }
    }

    fn send(mut self, mut output: Output<'_>, mut envelope: Envelope) -> Result<(), ExchangeOutcome> {
        if !envelope.send_body {
            output.last(envelope.head.len());
            output.write_all(&envelope.head).map_err(|_| output.failure())?;
        } else if let Some(Content::Stream(length, produce)) = self.stream {
            if length == Some(0) { output.last(envelope.head.len()); }
            output.write_all(&envelope.head).map_err(|_| output.failure())?;
            let mut writer = ResponseBody {
                output, remaining: length, chunked: !envelope.end.is_empty(), failed: None,
            };
            let produced = produce(&mut writer);
            writer.complete(produced, &envelope.end)?;
            output = writer.output;
        } else {
            loop {
                match &mut self.stream {
                    Some(Content::File(part)) if part.left > 0 => output.send_file(&envelope.head, part)?,
                    _ => {
                        let body = self.payload();
                        if self.finished(&envelope) { output.last(envelope.head.len() + body.len() + envelope.end.len()); }
                        output.write_parts(&envelope.head, body, &envelope.end).map_err(|_| output.failure())?
                    }
                }
                if !self.turn(&mut envelope).map_err(|_| ExchangeOutcome::ApplicationFailed)? { break; }
            }
        }
        // RFC 9112 §9.3. Finish this response before a new read can
        // block. A late or failed flush ends the session even on close.
        output.flush().map_err(|_| output.failure())
    }

    pub fn new(status: usize, body: Vec<u8>) -> Self {
        Self { status, headers: Vec::new(), body, trailers: Vec::new(), stream: None, switch: None, hints: None }
    }

    /// Supply an exact length, or None for chunked output. HEAD skips the producer.
    pub fn stream(status: usize, length: Option<usize>,
                  produce: impl FnOnce(&mut ResponseBody<'_>) -> io::Result<()> + Send + 'static) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::Stream(length, Box::new(produce)));
        response
    }

    /// Content made one piece at a time, for a client that may read slowly.
    /// The server calls `next` with an empty buffer once the client has taken
    /// the piece before. Add the next piece and return true, or add the last
    /// one and return false. A slow reader can release its listener worker
    /// when the framed piece fits `max_pending_response_bytes`. Any worker
    /// may make the next call. A `stream` callback keeps its worker.
    ///
    /// Give the exact length, or None for chunked output. A piece needs content
    /// unless it is the last. An error, an empty piece before the last or
    /// content that does not add up to the length ends the connection, or gives
    /// a 500 if it was the first piece. All pieces share one `write_timeout`.
    /// Do not wait for events in `next`. It would hold a worker, as `stream` does.
    /// Leave the public body empty. HEAD never calls `next`.
    pub fn pieces(status: usize, length: Option<usize>,
                  next: impl FnMut(&mut Vec<u8>) -> io::Result<bool> + Send + 'static) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::Pieces(Pieces { next: Box::new(next), left: length, end: None, done: false }));
        response
    }

    /// Reply with `length` bytes of an open file from `offset` (#417). Pass a
    /// `File`, or an `Arc<File>` to share one between replies. On Linux the
    /// kernel sends the bytes and the server never reads them. A slow client
    /// holds no worker. A file that is too short gives a 500. If it shrinks
    /// later, the reply ends short and the connection closes.
    ///
    /// The file closes with the reply. Never open a path from the request
    /// without checking that it stays in your folder.
    pub fn file(status: usize, file: impl Into<Arc<File>>, offset: u64, length: usize) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::File(FilePart::new(file.into(), offset, length)));
        response
    }

    /// Reply while the upload is still arriving. Return this straight from a
    /// streaming handler. The server flushes the head, then calls `produce`
    /// with the rest of the upload and a writer that flushes each segment.
    /// Read or drain to the end of the request: only then does the server
    /// send the last chunk and any trailers. If `produce` stops early, fails
    /// or a read fails, the reply stays incomplete and the connection closes.
    /// The reply is chunked. An HTTP/1.0 client gets the bytes unframed and
    /// the close ends them. Not for HEAD, CONNECT, 204, 205, 304, a buffered
    /// handler or the step after a hint: those get a closing 500 instead.
    /// The upload keeps its `body_timeout`. Output must also finish within
    /// `write_timeout` of the transfer. The earlier deadline ends both.
    pub fn duplex(status: usize,
                  produce: impl FnOnce(&mut Duplex<'_>) -> io::Result<()> + Send + 'static) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::Duplex(Box::new(produce)));
        response
    }

    /// Take the upload one piece at a time (#356). Return this straight from a
    /// streaming handler. The server calls `take` with what has arrived. Return
    /// None to go on, or the reply. While the client is slow the upload waits
    /// without a worker, unlike one read from `RequestBody`. Any worker may
    /// make the next call. Content that the handler has read itself is not
    /// repeated.
    ///
    /// Only the piece with `trailers` ends the upload, and it needs a reply.
    /// None there gives a 500. A reply before the end closes the connection.
    /// A cut, late or invalid upload drops `take` without that last piece, so
    /// commit nothing before it. The upload keeps its `body_timeout`. Do not
    /// wait for events in `take`. It would hold a worker. The final reply may
    /// use `pieces`, but not `receive` or `duplex`.
    pub fn receive(take: impl FnMut(UploadPiece<'_>) -> Option<Response> + Send + 'static) -> Self {
        let mut response = Self::new(200, Vec::new());
        response.stream = Some(Content::Receive(Box::new(take)));
        response
    }

    // Only a streaming handler can return these, and only once.
    fn needs_upload(&self) -> bool { matches!(self.stream, Some(Content::Duplex(_) | Content::Receive(_))) }

    fn is_duplex(&self) -> bool { matches!(self.stream, Some(Content::Duplex(_))) }

    /// Send `link` in a 103 Early Hints (RFC 8297 §2), flush it, then call
    /// `next` for another hint or the final response. Push more Link fields
    /// onto `headers` to send them in the same 103. A hint carries only Link
    /// fields. An HTTP/1.0 client gets no 103, only the final response
    /// (RFC 9110 §15.2). Its dropped hints still count toward `max_interim`.
    /// All hints, `next` calls and the final response share
    /// one `write_timeout`. Not for CONNECT or a protocol switch.
    pub fn early_hints(link: &str, next: impl FnOnce() -> Response + Send + 'static) -> Self {
        let mut response = Self::new(103, Vec::new());
        response.headers.push(("Link".to_owned(), link.as_bytes().to_vec()));
        response.hints = Some(Box::new(next));
        response
    }

    // RFC 8297 §2, RFC 9110 §15.2 and RFC 9112 §6.3. A 103 ends at the empty
    // line and has no content, framing or trailers. Check the whole section
    // before any byte of it is sent. Only Link is allowed, as in the C# and
    // Blood writers, so no framing or connection field can appear here. Go
    // sends the handler's whole field map except the content fields
    // (golang/go e580d34, src/net/http/server.go lines 1306-1320).
    fn hint_section(&self, wire: &mut Vec<u8>) -> Option<()> {
        if self.status != 103 || self.stream.is_some() || self.switch.is_some() || !self.body.is_empty()
            || !self.trailers.is_empty() || self.headers.is_empty() || self.headers.len() > message::MAX_FIELDS {
            return None;
        }
        wire.clear();
        wire.extend_from_slice(b"HTTP/1.1 103 Early Hints\r\n");
        for (name, value) in &self.headers {
            // A value of only spaces and tabs names no resource.
            if !name.eq_ignore_ascii_case("link") || !value.iter().any(|&c| c > 32) { return None; }
            Self::append_field(wire, "Link", value, 0)?;
        }
        wire.extend_from_slice(b"\r\n");
        if wire.len() > message::SECTION { return None; }
        Some(())
    }

    /// A fixed, borrowed UTF-8 body with an implicit text/plain Content-Type.
    /// Like a streaming response, leave the public body vector empty.
    pub fn static_text(status: usize, text: &'static str) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::StaticText(text));
        response
    }

    /// Send stored content without copying it. The server keeps a reference
    /// until the client has the reply, so replacing the stored value does not
    /// change a reply on its way. Leave the public body vector empty. With
    /// content in both places the client gets a 500.
    ///
    /// The whole framed reply counts toward `max_pending_response_bytes`
    /// when the listener parks a slow reader, even for shared content.
    pub fn shared(status: usize, content: Arc<Vec<u8>>) -> Self {
        let mut response = Self::new(status, Vec::new());
        response.stream = Some(Content::Shared(content));
        response
    }

    fn payload(&self) -> &[u8] {
        match &self.stream {
            Some(Content::Shared(content)) => content,
            Some(Content::StaticText(text)) => text.as_bytes(),
            _ => &self.body,
        }
    }

    pub fn text(status: usize, text: &str) -> Self {
        Self::from_string(status, text.to_owned())
    }

    /// Reuse an owned UTF-8 string as the plain-text response body.
    pub fn from_string(status: usize, text: String) -> Self {
        let mut response = Self::new(status, text.into_bytes());
        response.headers.push(("Content-Type".to_string(), b"text/plain; charset=utf-8".to_vec()));
        response
    }

    fn append_field(bytes: &mut Vec<u8>, name: &str, value: &[u8], start: usize) -> Option<()> {
        // RFC 9112 §5. The colon and space count even for an empty value.
        if outbound::field_fits(name.len(), value.len()) == 0
            || !name.bytes().all(message::token)
            || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c)) {
            return None;
        }
        bytes.extend_from_slice(name.as_bytes());
        bytes.extend_from_slice(b": ");
        bytes.extend_from_slice(value);
        bytes.extend_from_slice(b"\r\n");
        if bytes.len() - start > message::SECTION { return None; }
        Some(())
    }

    fn append_headers(&self, head: &mut Vec<u8>) -> Option<()> {
        const RESERVED: &[&str] = &[
            "content-length", "transfer-encoding", "connection", "date", "te", "keep-alive",
            "trailer", "proxy-connection", "upgrade", "host", "expect",
        ];
        for (name, value) in &self.headers {
            if RESERVED.iter().any(|field| name.eq_ignore_ascii_case(field)) { return None; }
            Self::append_field(head, name, value, 0)?;
        }
        Some(())
    }

    fn envelope(&self, close: bool, head_only: bool, nominated: bool, willing: bool, legacy: bool,
                protocol: Option<&str>) -> Option<Envelope> {
        if self.stream.is_some() && !self.body.is_empty() { return None; }
        let length = match &self.stream {
            Some(Content::Stream(length, _)) => *length,
            Some(Content::Pieces(pieces)) => pieces.left,
            Some(Content::File(part)) => Some(part.left),
            Some(Content::Duplex(_) | Content::Receive(_)) => None,
            _ => Some(self.payload().len()),
        };
        let static_text = matches!(self.stream, Some(Content::StaticText(_)));
        if length.is_none() && matches!(self.status, 204 | 205 | 304) { return None; }
        let plan = outbound::plan(self.status, length.unwrap_or(0), head_only);
        if plan == 0 { return None; }
        // An HTTP/1.0 client cannot read chunks or trailers. A stream of
        // unknown length ends when we close.
        let chunked = !legacy && outbound::trailers(plan, nominated, willing, !self.trailers.is_empty()) == 1;
        // The length slot becomes Transfer-Encoding. Trailer needs one more.
        // RFC 9110 §7.8. A 426 must name the acceptable protocol, and a sender of
        // Upgrade must list it in Connection. The name is reserved, so only this
        // writer can add it. Without a protocol there is no valid 426 (#136).
        let required = if self.status == 426 { Some(protocol?) } else { None };
        let slots = outbound::capacity(close || required.is_some(), plan == 3 || (plan == 2 && length.is_some()));
        if self.headers.len() + static_text as usize + chunked as usize + required.is_some() as usize > slots || self.trailers.len() > message::MAX_FIELDS {
            return None;
        }
        let mut head = if self.status == 200 {
            date::start("200 OK")
        } else {
            date::start(&format!("{} ", self.status))
        }?.into_bytes();
        if static_text {
            // The immutable line counts toward the same slot and final
            // section limits. No application bytes can enter this literal.
            head.extend_from_slice(b"Content-Type: text/plain; charset=utf-8\r\n");
        }
        self.append_headers(&mut head)?;
        if let Some(protocol) = required {
            Self::append_field(&mut head, "Connection", if close { b"close, Upgrade" } else { b"Upgrade" }, 0)?;
            Self::append_field(&mut head, "Upgrade", protocol.as_bytes(), 0)?;
        } else if close { head.extend_from_slice(b"Connection: close\r\n"); }
        let mut end = Vec::new();
        if !self.trailers.is_empty() {
            // RFC 9110 §§6.5.1, 6.6.2. Announce each name once in first-seen
            // spelling. Preserve every value and its order in the trailer block.
            let mut names: Vec<&str> = Vec::new();
            let mut declaration = Vec::new();
            if chunked {
                if !self.payload().is_empty() { end.extend_from_slice(b"\r\n"); }
                end.extend_from_slice(b"0\r\n");
            }
            let start = end.len();
            for (name, value) in &self.trailers {
                if !trailer_name(name) { return None; }
                Self::append_field(&mut end, name, value, start)?;
                if !names.iter().any(|prior| prior.eq_ignore_ascii_case(name)) {
                    // RFC 9110 §6.6.2. The native helper proves the exact
                    // append. This caller still owns case-insensitive selection.
                    declaration::append(&mut declaration, name.as_bytes());
                    names.push(name);
                }
            }
            end.extend_from_slice(b"\r\n");
            if end.len() - start > message::SECTION || outbound::field_fits("Trailer".len(), declaration.len()) == 0 {
                return None;
            }
            if chunked {
                head.extend_from_slice(b"Transfer-Encoding: chunked\r\n");
                Self::append_field(&mut head, "Trailer", &declaration, 0)?;
            } else {
                end.clear();
            }
        }
        if !chunked && plan >= 2 {
            if let Some(size) = length {
                write!(head, "Content-Length: {size}\r\n").ok()?;
            } else if plan == 3 && !legacy {
                head.extend_from_slice(b"Transfer-Encoding: chunked\r\n");
                end.extend_from_slice(b"0\r\n\r\n");
            }
        }
        head.extend_from_slice(b"\r\n");
        if head.len() > message::SECTION { return None; }
        // RFC 9112 §7.1. Empty content has only the final zero chunk.
        if chunked && !self.payload().is_empty() { write!(head, "{:x}\r\n", self.payload().len()).ok()?; }
        Some(Envelope { head, send_body: plan == 3, end })
    }
}

const MAX_WORKERS: usize = 1024;
const MAX_CONNECTIONS: usize = 1 << 20;
// The same default and ceiling as the C# and Blood servers (spec/EARLY-HINTS.md).
const MAX_INTERIM: usize = 16;

/// A decoded request-body limit shared by listeners and hosted transports.
/// Clone the handle before passing it to each ServerOptions. Cloning keeps
/// the same balance, including reservations held by an earlier listener.
#[derive(Clone)]
pub struct RequestBodyBudget {
    shared: Arc<BodyBalance>,
}

struct BodyBalance {
    capacity: usize,
    available: AtomicUsize,
}

impl RequestBodyBudget {
    pub fn new(capacity: usize) -> Self {
        Self { shared: Arc::new(BodyBalance { capacity, available: AtomicUsize::new(capacity) }) }
    }

    pub fn capacity(&self) -> usize { self.shared.capacity }

    /// A snapshot for diagnostics. Only the atomic reservation grants space.
    pub fn available(&self) -> usize { self.shared.available.load(Ordering::Relaxed) }
}

/// One hard limit for participating listeners and hosted transports.
/// Clone the handle into every ServerOptions in the same resource domain.
#[derive(Clone)]
pub struct ConnectionBudget {
    available: Arc<AtomicUsize>,
}

impl ConnectionBudget {
    pub fn new(capacity: usize) -> Self {
        Self { available: Arc::new(AtomicUsize::new(capacity)) }
    }

    /// Diagnostic snapshot. Only a successful reservation grants slots.
    pub fn free(&self) -> usize { self.available.load(Ordering::Relaxed) }
}

// spec/CONNECTIONS.md, shared slots (#452). The owner can move from a
// bound Server into GracefulServer. A ShutdownHandle never owns the lease.
struct ConnectionLease {
    budget: ConnectionBudget,
    count: usize,
}

impl Drop for ConnectionLease {
    fn drop(&mut self) {
        self.budget.available.fetch_add(self.count, Ordering::Relaxed);
    }
}

pub struct ServerOptions {
    /// Optional reports for finished exchanges and listeners. No idle events.
    pub observer: Option<Arc<dyn ExchangeObserver>>,
    /// Requests served at once, each on its own thread. A connection keeps
    /// its worker for 100 ms after a reply, and only while another is free.
    pub workers: usize,
    /// Open connections, at least one per worker. A quiet one needs no
    /// thread. A graceful listener uses two descriptors for each.
    pub max_connections: usize,
    /// Reserve max_connections at listener setup, or one per hosted
    /// connection before HTTP I/O. None leaves admission to the host.
    pub connection_budget: Option<ConnectionBudget>,
    /// Concurrent sockets per peer IPv4 address or IPv6 /64 on this listener.
    /// Zero disables the limit. Hosts supplying connections own admission.
    pub max_connections_per_address: usize,
    /// Backoff after a failed accept. Interrupted calls retry immediately.
    pub accept_retry_delay: Duration,
    pub max_requests: usize,
    pub max_body_bytes: usize,
    /// Private limit per listener or ServerProtocol when body_budget is None.
    pub max_buffered_body_bytes: usize,
    /// Per-listener target for replies waiting off worker. None uses
    /// `max_buffered_body_bytes` even with a shared request budget. Some(0)
    /// keeps writes on workers. Charge the whole framed reply or current
    /// piece, including bytes sent. A larger reply stays on its worker.
    /// Under pressure the listener sheds waiting replies. This policy
    /// does not cap allocations or change request admission.
    pub max_pending_response_bytes: Option<usize>,
    /// A shared limit replaces the private limit for buffered requests.
    pub body_budget: Option<RequestBodyBudget>,
    /// Optional shared CPU and memory readings for new work. None keeps fixed
    /// admission. Hard limits apply in every mode.
    pub admission_pressure: Option<AdmissionPressure>,
    /// Absolute budget for the start line and all header fields.
    pub header_timeout: Duration,
    /// Includes chunk framing and trailers. Starts after any 100 Continue.
    /// The body earns one more second for every 64 KiB of content received,
    /// so the longest a body can take is this plus max_body_bytes / 64 KiB
    /// seconds: 286 s by default. A declared length earns nothing.
    pub body_timeout: Duration,
    /// One absolute budget per ordinary response, including 100 Continue separately.
    pub write_timeout: Duration,
    /// Most 1xx responses for one request, from 1 to 16. A 100 Continue
    /// counts as one, and so does a hint dropped for HTTP/1.0. A handler
    /// that asks for more gets a closing 500.
    pub max_interim: usize,
    /// Send 100 Continue when a streaming handler first reads the body, and not
    /// before it runs. A handler that answers without a read leaves it unsent.
    pub continue_on_read: bool,
    /// Exact CONNECT authority with port. None disables tunneling.
    pub tunnel_authority: Option<String>,
    /// One supported protocol name and optional version.
    pub upgrade_protocol: Option<String>,
    /// Exact case-sensitive method names. CONNECT uses tunnel_authority.
    pub upgrade_methods: Vec<String>,
    /// Allow a completed upload on any of the configured Upgrade methods.
    pub allow_upgrade_with_body: bool,
    /// Single budget for the switching head, flush and borrowed channel.
    pub handoff_timeout: Duration,
    /// Absolute deadline for discarding late input after output shutdown.
    pub drain_timeout: Duration,
}

impl Default for ServerOptions {
    fn default() -> Self {
        Self {
            observer: None,
            workers: phase::DEFAULT_WORKERS,
            max_connections: phase::DEFAULT_CONNECTIONS,
            connection_budget: None,
            max_connections_per_address: 0,
            accept_retry_delay: Duration::from_millis(phase::ACCEPT_BACKOFF_MS),
            max_requests: MAX_REQUESTS,
            max_body_bytes: message::MAX_BODY,
            max_buffered_body_bytes: 128 * 1024 * 1024,
            max_pending_response_bytes: None,
            body_budget: None,
            admission_pressure: None,
            header_timeout: Duration::from_secs(phase::HEADER_SECONDS),
            body_timeout: Duration::from_secs(phase::BODY_SECONDS),
            write_timeout: Duration::from_secs(30),
            max_interim: MAX_INTERIM,
            continue_on_read: false,
            tunnel_authority: None,
            upgrade_protocol: None,
            upgrade_methods: vec!["GET".to_owned()],
            allow_upgrade_with_body: false,
            handoff_timeout: Duration::from_secs(5),
            drain_timeout: Duration::from_millis(phase::DRAIN_MILLIS),
        }
    }
}

impl ServerOptions {
    fn validate(&self) -> io::Result<()> {
        let durations = [
            self.accept_retry_delay,
            self.header_timeout,
            self.body_timeout,
            self.write_timeout,
            self.handoff_timeout,
            self.drain_timeout,
        ];
        // Validate capacity, not the balance another server happens to
        // leave free while this one starts.
        let capacity = self.body_budget.as_ref()
            .map_or(self.max_buffered_body_bytes, RequestBodyBudget::capacity);
        if !(1..=MAX_WORKERS).contains(&self.workers)
            || !(self.workers..=MAX_CONNECTIONS).contains(&self.max_connections)
            || !(1..=MAX_REQUESTS).contains(&self.max_requests)
            || !(1..=MAX_INTERIM).contains(&self.max_interim)
            || !self.valid_handoff()
            || self.max_body_bytes > message::MAX_BODY
            || capacity < self.max_body_bytes
            || durations.iter().any(|d| d.is_zero() || d.as_nanos() > u64::MAX as u128)
        {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "invalid server options"));
        }
        Ok(())
    }
}

// Only the counter is shared. No payload is published through it.
struct Reservation<'a> {
    available: &'a AtomicUsize,
    bytes: usize,
}

impl<'a> Reservation<'a> {
    fn take(available: &'a AtomicUsize, bytes: usize) -> Option<Self> {
        if bytes != 0 {
            available.fetch_update(Ordering::Relaxed, Ordering::Relaxed,
                |free| free.checked_sub(bytes)).ok()?;
        }
        Some(Self { available, bytes })
    }

    // Capacity that outlives its worker. Exactly one `resume` gets it back.
    fn keep(self) { std::mem::forget(self); }

    fn resume(available: &'a AtomicUsize, bytes: usize) -> Self { Self { available, bytes } }
}

impl Drop for Reservation<'_> {
    fn drop(&mut self) {
        if self.bytes != 0 {
            self.available.fetch_add(self.bytes, Ordering::Relaxed);
        }
    }
}

/// Shared connection policy and buffered request budget for a listener
/// or an application supplying its own duplex transports.
pub struct ServerProtocol {
    private_available: AtomicUsize,
    options: ServerOptions,
}

pub struct Server {
    listener: TcpListener,
    addresses: Arc<phase::AddressLimit>,
    protocol: ServerProtocol,
    pool_available: AtomicUsize,
    // Last to drop, after the listener and its protocol.
    _lease: Option<ConnectionLease>,
}

impl Server {
    pub fn bind(address: &str, options: ServerOptions) -> io::Result<Self> {
        outcomes::startup(options.observer.clone(), Self::bind_listener(address, options))
    }

    fn bind_listener(address: &str, options: ServerOptions) -> io::Result<Self> {
        let protocol = ServerProtocol::new(options)?;
        let lease = protocol.reserve_listener()?;
        let listener = TcpListener::bind(address)?;
        shutdown::lengthen_queue(&listener);
        Ok(Self::new(listener, protocol, lease))
    }

    fn new(listener: TcpListener, protocol: ServerProtocol, lease: Option<ConnectionLease>) -> Self {
        let addresses = Arc::new(phase::AddressLimit::new(protocol.options.max_connections_per_address));
        Self { listener, addresses, protocol, pool_available: AtomicUsize::new(1), _lease: lease }
    }

    /// Share the handler across workers. RFC 9112 §9.3.2 orders responses
    /// on one connection. Waiting for its next request must not block peers.
    pub fn serve(&self, handler: impl Fn(Request) -> Response + Sync) -> io::Result<()> {
        self.listen(&|guest| self.drive(guest, true, |request, _| handler(request), None))
    }

    /// Buffer the request body as in serve, retaining only selected initial
    /// headers for the application. Every trailer is still available.
    pub fn serve_selected(&self, plan: &HeaderSelection, handler: impl Fn(SelectedRequest<'_>) -> Response + Sync)
        -> io::Result<()> {
        self.listen(&|guest| self.drive_with(guest, true, Capture::Headers(plan),
            |request, _, matched, _| Some(handler(SelectedRequest::new(matched.names()?, request))), None))
    }

    /// Share one endpoint table and its admission counters across all workers.
    pub fn serve_endpoints(&self, endpoints: &Endpoints) -> io::Result<()> {
        self.listen(&|guest| self.drive_endpoints(guest, endpoints, None))
    }

    fn drive_endpoints(&self, guest: Visit<'_>, endpoints: &Endpoints,
                       worker: Option<&shutdown::Worker<'_>>) -> (Option<()>, Option<room::Link>) {
        self.drive_with(guest, true, Capture::Routes(endpoints),
            |request, body, matched, field| matched.dispatch(request, body, field), worker)
    }

    /// Dispatch after head validation. Read or drain the body for reuse.
    pub fn serve_streaming(&self, handler: impl Fn(Request, &mut RequestBody<'_>) -> Response + Sync)
        -> io::Result<()> {
        self.listen(&|guest| self.drive(guest, false, &handler, None))
    }

    // The calling thread is the keeper of the room (room.rs).
    fn listen(&self, serve: &(impl Fn(Visit<'_>) -> (Option<()>, Option<room::Link>) + Sync)) -> io::Result<()> {
        // The ordinary listener has no stop signal. Only a failed setup returns.
        outcomes::startup(self.protocol.options.observer.clone(), self.run_listener(serve))
    }

    fn run_listener(&self, serve: &(impl Fn(Visit<'_>) -> (Option<()>, Option<room::Link>) + Sync)) -> io::Result<()> {
        // Each concurrent serve(&self) would start its own room. A single
        // listener reservation covers exactly one room, even during startup.
        let _pool = if self._lease.is_some() {
            Some(Reservation::take(&self.pool_available, 1).ok_or(io::ErrorKind::WouldBlock)?)
        } else { None };
        self.listener.set_nonblocking(true)?;
        let room = Room::new(self.rules(), false)?;
        let run = |index: usize| room.work(index, &self.listener, &self.addresses, false,
            &|| Some(self.listener.accept()),
            &|mut guest| {
                let slot = guest.slot(&room, index, &self.listener);
                let (socket, record) = guest.split();
                let socket = serve(Visit { socket, slot: Some(&slot) }).1?;
                Some(record.join(socket, &slot))
            });
        phase::start_workers(self.protocol.options.workers, || Ok(std::thread::Builder::new()), run, || {
            if let Err(error) = room.open(&self.listener) { room.ring(); return Err(error); }
            let report = |outcome| self.protocol.report(outcome);
            loop { room.keep(&self.listener, None, &report); }
        })?
    }

    fn rules(&self) -> Rules {
        let options = &self.protocol.options;
        Rules {
            connections: options.max_connections, header_timeout: options.header_timeout, body_timeout: options.body_timeout,
            write_timeout: options.write_timeout,
            unsent: options.max_pending_response_bytes.unwrap_or(options.max_buffered_body_bytes),
            drain_timeout: options.drain_timeout, retry_delay: options.accept_retry_delay,
        }
    }

    pub fn serve_connection(&self, socket: TcpStream, mut handler: impl FnMut(Request) -> Response) -> Option<()> {
        let _lease = self.protocol.reserve_connections(1).ok()?;
        self.drive(Visit { socket: room::Link::Bare(socket), slot: None }, true, |request, _| handler(request), None).0
    }

    pub fn serve_connection_streaming(&self, socket: TcpStream,
        handler: impl FnMut(Request, &mut RequestBody<'_>) -> Response) -> Option<()> {
        let _lease = self.protocol.reserve_connections(1).ok()?;
        self.drive(Visit { socket: room::Link::Bare(socket), slot: None }, false, handler, None).0
    }

    fn drive(&self, visit: Visit<'_>, buffer: bool,
             mut handler: impl FnMut(Request, &mut RequestBody<'_>) -> Response,
             worker: Option<&shutdown::Worker<'_>>) -> (Option<()>, Option<room::Link>) {
        self.drive_with(visit, buffer, Capture::Full, |request, body, _, _| Some(handler(request, body)), worker)
    }

    // Returns the socket as well if the connection should wait for its next
    // request without this worker.
    fn drive_with(&self, visit: Visit<'_>, buffer: bool, capture: Capture<'_>,
             mut handler: impl FnMut(Request, &mut RequestBody<'_>, Matched<'_>, &message::Slot) -> Option<Response>,
             worker: Option<&shutdown::Worker<'_>>) -> (Option<()>, Option<room::Link>) {
        let Visit { socket, slot } = visit;
        // The header and body can be separate small writes. Avoid waiting for
        // a delayed ACK before completing a response on a reused connection.
        if slot.is_none_or(|slot| slot.used() == 0) && socket.set_nodelay(true).is_err() { return (None, None); }
        let mut reader = socket.reader();
        let idle: Option<room::Idle<'_, TcpStream>> = match slot {
            Some(slot) => Some((slot, &room::readable)),
            None => None,
        };
        let outcome = self.protocol.session(&mut reader, buffer, capture, &mut handler, worker, idle);
        if slot.is_some_and(|slot| slot.parting()) { return (outcome, Some(room::Link::new(reader))); }
        // Both normal completion and early error replies own the same teardown.
        phase::finish_output(reader.get_mut(), self.protocol.options.drain_timeout);
        (outcome, None)
    }
}

// A connection as one worker sees it. Callers' own sockets have no slot.
struct Visit<'a> {
    socket: room::Link,
    slot: Option<&'a room::Slot<'a>>,
}

pub(crate) enum Dispatch<P> {
    Read(P),
    Answered,
    Finished,
}

impl ServerProtocol {
    // A blocking host can choose an application from the head, before a
    // client waiting for 100 Continue sends its first body byte (#323).
    pub(crate) fn serve_planned<T: ServerTransport, P>(&self, reader: &mut BufReader<T>,
        prepare: impl FnMut(&mut BufReader<T>, &message::Head, bool) -> Option<Dispatch<P>>,
        mut handle: impl FnMut(P, Request) -> Option<Response>) -> Option<()> {
        self.session_with(reader, true, Capture::Full, prepare,
            &mut |plan, request, _, _, _| handle(plan, request), None, None)
    }

    pub fn new(options: ServerOptions) -> io::Result<Self> {
        options.validate()?;
        let private_available = AtomicUsize::new(options.max_buffered_body_bytes);
        Ok(Self { options, private_available })
    }

    fn reserve_listener(&self) -> io::Result<Option<ConnectionLease>> {
        // A parked peer still owns a connection. Charge slots, not workers.
        self.reserve_connections(self.options.max_connections)
    }

    fn reserve_connections(&self, count: usize) -> io::Result<Option<ConnectionLease>> {
        let Some(budget) = &self.options.connection_budget else { return Ok(None); };
        // Only the count is shared. No connection state is published here.
        budget.available.fetch_update(Ordering::Relaxed, Ordering::Relaxed,
            |free| free.checked_sub(count)).map_err(|_| io::ErrorKind::WouldBlock)?;
        Ok(Some(ConnectionLease { budget: budget.clone(), count }))
    }

    /// Consume one transport. The transport's Drop owns final teardown.
    /// All hosted variants return None on a slot shortfall without HTTP I/O.
    /// Declare the reader after the lease so teardown precedes the refund.
    pub fn serve_transport<T: ServerTransport>(&self, transport: T, mut handler: impl FnMut(Request) -> Response)
        -> Option<()> {
        let _lease = self.reserve_connections(1).ok()?;
        let mut reader = BufReader::new(transport);
        self.session(&mut reader, true, Capture::Full,
            &mut |request, _, _, _| Some(handler(request)), None, None)
    }

    /// Like serve_selected, on one caller-supplied transport.
    pub fn serve_transport_selected<T: ServerTransport>(&self, transport: T, plan: &HeaderSelection,
        mut handler: impl FnMut(SelectedRequest<'_>) -> Response) -> Option<()> {
        let _lease = self.reserve_connections(1).ok()?;
        let mut reader = BufReader::new(transport);
        self.session(&mut reader, true, Capture::Headers(plan),
            &mut |request, _, matched, _| Some(handler(SelectedRequest::new(matched.names()?, request))), None, None)
    }

    /// Apply a shared table to one hosted connection.
    pub fn serve_transport_endpoints<T: ServerTransport>(&self, transport: T, endpoints: &Endpoints) -> Option<()> {
        let _lease = self.reserve_connections(1).ok()?;
        let mut reader = BufReader::new(transport);
        self.session(&mut reader, true, Capture::Routes(endpoints),
            &mut |request, body, matched, field| matched.dispatch(request, body, field), None, None)
    }

    pub fn serve_transport_streaming<T: ServerTransport>(&self, transport: T,
        mut handler: impl FnMut(Request, &mut RequestBody<'_, T>) -> Response) -> Option<()> {
        let _lease = self.reserve_connections(1).ok()?;
        let mut reader = BufReader::new(transport);
        self.session(&mut reader, false, Capture::Full,
            &mut |request, body, _, _| Some(handler(request, body)), None, None)
    }

    // For a request head that ended while no worker had it.
    fn report(&self, outcome: ExchangeOutcome) {
        if let Some(observer) = self.options.observer.as_deref() { observer.ended(outcome); }
    }

    fn reserve(&self, bytes: usize, held: bool) -> Option<Reservation<'_>> {
        // Borrow the exact counter that Drop must refund. The private path
        // needs no heap allocation and a shared handle is cloned only at setup.
        let available = match &self.options.body_budget {
            Some(budget) => &budget.shared.available,
            None => &self.private_available,
        };
        if held { return Some(Reservation::resume(available, bytes)); }
        Reservation::take(available, bytes)
    }

    fn reject(&self, socket: &mut dyn ServerTransport, status: &str) -> Option<()> {
        let mut output = Output::new(socket, self.options.write_timeout);
        date::reject(&mut output, status)?;
        output.flush().ok()
    }

    // The final response after a hint keeps the hint's clock.
    fn output<'a>(&self, socket: &'a mut dyn ServerTransport, hinted: Option<phase::Budget>) -> Output<'a> {
        match hinted {
            Some(budget) => Output::with(socket, budget, None),
            None => Output::new(socket, self.options.write_timeout),
        }
    }

    // RFC 9112 §§7.1, 8, 9.3 and spec/DUPLEX-RESPONSE.md. The head is on
    // the wire before the producer runs. After that a failure can only end
    // the connection. It never starts a second status line, and the last
    // chunk goes out only after the whole upload was read and the producer
    // returned success.
    fn duplex(&self, input: &mut dyn request_body::Upload, produce: DuplexProducer, envelope: &Envelope,
              chunked: bool, worker: Option<&shutdown::Worker<'_>>, whole: &Cell<bool>) -> Result<(), ExchangeOutcome> {
        let (budget, write_first) = input.share_deadline(self.options.write_timeout);
        let late = if write_first { ExchangeOutcome::ResponseTimeout } else { ExchangeOutcome::BodyTimeout };
        let mut duplex = Duplex { input, budget, late, chunked, failed: None };
        duplex.commit(&envelope.head, None)?;
        let produced = produce(&mut duplex);
        let expired = duplex.budget.remaining() == 0;
        let produced = produced.is_ok() && !worker.is_some_and(|slot| slot.cancelled());
        if outbound::duplex_end(duplex.input.ended(), !duplex.input.broken(),
                                duplex.failed.is_none() && !expired, produced) != 1 {
            // A parallel failure wakes its sibling. Preserve the first cause
            // even if shutdown made a pending read report a secondary EOF.
            return Err(duplex.failed.or_else(|| duplex.input.fault(late))
                .unwrap_or(if expired { late } else { ExchangeOutcome::ApplicationFailed }));
        }
        duplex.commit(&envelope.end, Some(whole))
    }

    fn session<T: ServerTransport>(&self, reader: &mut BufReader<T>, buffer: bool,
               capture: Capture<'_>,
               handler: &mut impl FnMut(Request, &mut RequestBody<'_, T>, Matched<'_>, &message::Slot) -> Option<Response>,
               worker: Option<&shutdown::Worker<'_>>, idle: Option<room::Idle<'_, T>>) -> Option<()> {
        self.session_with(reader, buffer, capture, |_, _, _| Some(Dispatch::Read(())),
            &mut |(), request, body, matched, field| handler(request, body, matched, field), worker, idle)
    }

    // The host may answer from the validated head before granting Continue.
    // Read carries its decision into the ordinary buffered or streaming handler.
    // Only a host that owns the connection may finish an exchange itself.
    fn session_with<T: ServerTransport, P>(&self, reader: &mut BufReader<T>, buffer: bool,
               capture: Capture<'_>,
               prepare: impl FnMut(&mut BufReader<T>, &message::Head, bool) -> Option<Dispatch<P>>,
               handler: &mut impl FnMut(P, Request, &mut RequestBody<'_, T>, Matched<'_>, &message::Slot) -> Option<Response>,
               worker: Option<&shutdown::Worker<'_>>, idle: Option<room::Idle<'_, T>>) -> Option<()> {
        let cut = Cell::new(false);
        let result = self.exchanges(reader, buffer, capture, prepare, handler, worker, idle, &cut);
        if cut.get() { reader.get_mut().abandon(); }
        result
    }

    fn exchanges<T: ServerTransport, P>(&self, reader: &mut BufReader<T>, buffer: bool,
               capture: Capture<'_>,
               mut prepare: impl FnMut(&mut BufReader<T>, &message::Head, bool) -> Option<Dispatch<P>>,
               handler: &mut impl FnMut(P, Request, &mut RequestBody<'_, T>, Matched<'_>, &message::Slot) -> Option<Response>,
               worker: Option<&shutdown::Worker<'_>>, idle: Option<room::Idle<'_, T>>,
               cut: &Cell<bool>) -> Option<()> {
        let supported = self.options.upgrade_protocol.as_deref().and_then(|s| message::protocol(s.as_bytes()));
        let mut line = Vec::new();
        let served = idle.map_or(0, |(slot, _)| slot.used());
        // The first request here can be one whose body another worker began.
        // It was admitted then, so a stop no longer turns it away.
        let mut upload = idle.and_then(|(slot, _)| slot.upload());
        let mut timers = idle.map_or_else(Timers::default, |(slot, _)| slot.timers.take());
        for index in served..self.options.max_requests {
            if let Some((slot, _)) = idle { slot.freed(); }
            let mut armed = std::mem::take(&mut timers);
            let mut upload = upload.take().map(|it| *it);
            if let (Some(slot), None) = (worker, &upload) { slot.phase(false)?; }
            let again = upload.as_mut().map(|it| std::mem::take(&mut it.head));
            let mut head = Intake::head(Phase::new(reader, self.options.header_timeout), idle, again);
            head.phase.armed = armed.read;
            // A failed idle read ends this request attempt. In particular,
            // bytes buffered by a late refill must never reach the parser.
            let mut first = match head.begin(upload.is_some()) {
                Ok(true) => message::line(&mut head, &mut line, message::LINE_WIRE),
                Ok(false) => return Some(()),
                Err(_) => {
                    if let Some((slot, _)) = idle && slot.parted(index) {
                        armed.read = head.phase.armed;
                        slot.timers.set(armed);
                        return None;
                    }
                    None
                }
            };
            // RFC 9112 §2.2. Ignore one empty line before a request line. Some clients
            // send a CRLF after a body. Exactly one, so the skip is bounded
            // (CVE-2003-0132). See spec/FRAMING.md.
            if first == Some(true) && line.is_empty() {
                first = message::line(&mut head, &mut line, message::LINE_WIRE);
            }
            // The rest of the head is slow. Another worker continues.
            if first.is_none() && idle.is_some_and(|(slot, _)| slot.parted(index)) { return None; }
            if first == Some(false) { return Some(()); }
            let handed = Cell::new(false);
            let mut exchange = outcomes::Exchange {
                observer: if head.phase.saw_byte { self.options.observer.as_deref() } else { None },
                worker,
                outcome: ExchangeOutcome::Rejected,
                // A reply that waited for its client has begun, even if a stop
                // now ends this exchange before the next line of it (#436).
                replying: upload.as_ref().is_some_and(|it| matches!(it.stage, room::Stage::Reply(_))),
                whole: &handed,
                cut,
            };
            if first.is_none() {
                if worker.is_some_and(|slot| slot.stopping()) {
                    exchange.outcome = ExchangeOutcome::Cancelled;
                    return None;
                }
                if let Some(failure) = head.phase.read_failure(ExchangeOutcome::HeaderTimeout) {
                    exchange.outcome = failure;
                    return None;
                }
                return self.reject(reader.get_mut(), message::overlong_status(&line));
            }
            if message::unsupported_major(&line) {
                // RFC 9110 §15.6.6. Say why, as C# and the fixtures do. The
                // differential fuzzer found this reply empty here (#88).
                let head = date::start("505 HTTP Version Not Supported")?;
                let body = if line.starts_with(b"HEAD ") { "" } else { "HTTP/1.1 required\n" };
                let mut output = Output::new(reader.get_mut(), self.options.write_timeout);
                output.write_all(format!("{head}Connection: close\r\nContent-Type: text/plain\r\nContent-Length: 18\r\n\r\n{body}").as_bytes()).ok()?;
                return output.flush().ok();
            }
            let mut refusal = "400 Bad Request";
            let mut matched = Matched::Full;
            let mut field = message::Slot::Empty;
            let Some(h) = message::read_head_capturing(&mut head, &line, None, supported, &mut refusal, &mut field, |method, target| {
                matched = capture.resolve(method, target);
                matched.names()
            }) else {
                if idle.is_some_and(|(slot, _)| slot.parted(index)) {
                    // The exchange goes on elsewhere and ends once.
                    exchange.observer = None;
                    return None;
                }
                if worker.is_some_and(|slot| slot.stopping()) {
                    exchange.outcome = ExchangeOutcome::Cancelled;
                    return None;
                }
                if let Some(failure) = head.phase.read_failure(ExchangeOutcome::HeaderTimeout) {
                    exchange.outcome = failure;
                    return None;
                }
                return self.reject(reader.get_mut(), refusal);
            };
            armed.read = head.phase.armed;
            let whole = head.finish();
            match capability::request_error(h.mode, h.unsupported) {
                0 => {}
                501 => return self.reject(reader.get_mut(), "501 Not Implemented"),
                _ => return self.reject(reader.get_mut(), "400 Bad Request"),
            }
            if h.refused_expectation {
                return self.reject(reader.get_mut(), "417 Expectation Failed");
            }
            let tunnel = h.method == "CONNECT";
            // The same order as C# and Blood. A length no server of ours can
            // take was refused when its line arrived.
            let (buffer, limit) = matched.policy(buffer, self.options.max_body_bytes);
            if h.size > limit && !(tunnel && self.options.tunnel_authority.is_none()) {
                return self.reject(reader.get_mut(), "413 Content Too Large");
            }
            let close = h.close || index + 1 == self.options.max_requests;
            let eligible = match self.options.eligible(&h, close) {
                Ok(value) => value,
                Err(status) => return self.reject(reader.get_mut(), status),
            };
            // The last refusal, so a request with another fault keeps that answer (#135).
            if h.misdirected {
                return self.reject(reader.get_mut(), "421 Misdirected Request");
            }
            // #441, spec/OVERLOAD.md. Decide once, before either form of Continue
            // (RFC 9110 §10.1.1). A request that comes back keeps its decision.
            // The table's own 404 and 400 below keep their places.
            let mut draining = upload.as_ref().is_some_and(|it| it.draining);
            if let (Some(readings), None) = (&self.options.admission_pressure, &upload)
                && !matched.not_found() && matched.accepts(&field)
            {
                let mode = readings.mode();
                if mode == pressure::REFUSE || mode == pressure::DRAIN && eligible {
                    if let Some(slot) = worker {
                        exchange.outcome = ExchangeOutcome::Cancelled;
                        slot.phase(true)?;
                    }
                    exchange.outcome = ExchangeOutcome::Overloaded;
                    return self.reject(reader.get_mut(), "503 Service Unavailable");
                }
                draining = mode == pressure::DRAIN;
            }
            let close = close || draining;
            let plan = match prepare(reader, &h, close)? {
                Dispatch::Read(plan) => plan,
                Dispatch::Finished => return Some(()),
                Dispatch::Answered if close => break,
                Dispatch::Answered => continue,
            };
            // An unmatched upload has no consumer. Do not grant Continue or
            // keep a connection with an unread message body.
            if matched.not_found() && (h.mode == policy::Mode::Chunks || h.size > 0) {
                return self.reject(reader.get_mut(), "404 Not Found");
            }
            if !matched.accepts(&field) {
                return self.reject(reader.get_mut(), "400 Bad Request");
            }
            // Stop must honor any 100 Continue granted beyond this point.
            if let (Some(slot), None) = (worker, &upload) {
                exchange.outcome = ExchangeOutcome::Cancelled;
                slot.phase(true)?;
                exchange.outcome = ExchangeOutcome::Rejected;
            }
            // Local admission policy before RFC 9110 §10.1.1 Continue. Chunk
            // sizes are unknown until decoding. Hold capacity through output.
            let Some(permits) = matched.admit(upload.is_some()) else {
                exchange.outcome = ExchangeOutcome::Overloaded;
                return self.reject(reader.get_mut(), "503 Service Unavailable");
            };
            let bytes = if !buffer { 0 } else if h.mode == policy::Mode::Chunks { limit } else { h.size };
            if let Some((slot, _)) = idle { slot.handles(bytes); }
            let Some(reservation) = self.reserve(bytes, upload.is_some()) else {
                exchange.outcome = ExchangeOutcome::Overloaded;
                return self.reject(reader.get_mut(), "503 Service Unavailable");
            };
            let expects = upload.is_none() && h.expect && (h.mode == policy::Mode::Chunks || h.size > 0);
            let later = expects && !buffer && self.options.continue_on_read;
            if expects && !later {
                // RFC 9110 §10.1.1. The peer may be waiting for the grant
                // before sending a body. See spec/HANDOFF.md and #66.
                let mut grant = Output::new(reader.get_mut(), self.options.write_timeout);
                if grant.write_all(b"HTTP/1.1 100 Continue\r\n\r\n").and_then(|_| grant.flush()).is_err() {
                    exchange.outcome = grant.failure();
                    return None;
                }
            }
            if worker.is_some_and(|slot| slot.cancelled()) { return None; }
            let head_only = h.method == "HEAD";
            let nominated = h.nominates(b"te");
            let (mut body, cursor, partial, taking) = match upload.map(|it| it.stage) {
                Some(room::Stage::Body(body, state)) => (body, state.cursor, Some(state.partial), None),
                Some(room::Stage::Pieces(take, state)) => (Vec::new(), state.cursor, Some(state.partial), Some(take)),
                Some(room::Stage::Reply(mut reply)) => {
                    let Some((slot, _)) = idle else { return None; };
                    let mut output = Output::new(reader.get_mut(), self.options.write_timeout);
                    output.whole = Some(&handed);
                    slot.resume(&mut output.budget);
                    match output.deliver(&mut reply, slot, true, &mut 0) {
                        Ok(true) => {}
                        Ok(false) => {
                            exchange.observer = None;
                            leave(slot, index, whole, draining, room::Stage::Reply(reply), permits, reservation);
                            return None;
                        }
                        Err(_) => {
                            // Its memory was needed, or its time was up.
                            if slot.over { cut.set(true); }
                            exchange.outcome = if reply.failed { ExchangeOutcome::ApplicationFailed } else { output.failure() };
                            return None;
                        }
                    }
                    exchange.outcome = ExchangeOutcome::Completed;
                    if reply.close { break; }
                    slot.recycle(whole);
                    continue;
                }
                None => (Vec::new(), Cursor::new(&h, limit), None, None),
            };
            let mut payload = Phase::new(reader, self.options.body_timeout);
            payload.cancellation = worker.map(|slot| slot.cancellation());
            let mut trailers = Vec::new();
            let mut input = RequestBody::new(payload, cursor);
            if !buffer && !h.legacy { input = input.informed(self.options.write_timeout); }
            if later { input = input.waiting(self.options.write_timeout, self.options.body_timeout); }
            let mut partial = partial;
            if buffer && !input.is_complete() {
                let (payload, mut cursor) = input.parts();
                let mut source = Intake::body(payload, idle, partial.take());
                if cursor.collect_into(&mut source, &mut body) {
                    cursor.swap_trailers(&mut trailers);
                    input = RequestBody::new(source.done(), cursor);
                } else {
                    if let Some((slot, _)) = idle.filter(|(slot, _)| slot.parted(index)) {
                        // The rest is slow. Everything this request holds goes
                        // with it, and the exchange ends once, elsewhere.
                        exchange.observer = None;
                        leave(slot, index, whole, draining, room::Stage::Body(body, cursor.pause(source.partial())), permits, reservation);
                        return None;
                    }
                    if let Some(failure) = source.phase.read_failure(ExchangeOutcome::BodyTimeout) {
                        exchange.outcome = failure;
                        return None;
                    }
                    // RFC 9110 §15.5.14. Preserve the chunk reader's 413
                    // on the buffered path as well as the streaming path.
                    let status = cursor.failure().unwrap_or("400 Bad Request");
                    return self.reject(reader.get_mut(), status);
                }
                if worker.is_some_and(|slot| slot.cancelled()) { return None; }
            }
            // RFC 9112 §9.3.2. Dispatch is sequential even when a successor
            // is already buffered (spec/PIPELINING.md).
            exchange.outcome = ExchangeOutcome::ApplicationFailed;
            let mut response = match taking {
                // The handler has seen this request. Go on with its upload.
                Some(take) => Response::receive(take),
                None => handler(plan, Request {
                    method: h.method, target: h.target, authority: h.authority,
                    headers: h.fields, body, trailers,
                    upgrade_protocol: if eligible && !tunnel { self.options.upgrade_protocol.clone() } else { None },
                }, &mut input, matched, &field)?,
            };
            drop(field);
            // These take the rest of the body, so a client that waits must send it.
            if later && response.needs_upload() { let _ = input.granted(); }
            // RFC 9112 §9.3, CVE-2022-22720. A failed drain overrides a
            // handler response. Normal early return must announce closure.
            if let Some(status) = input.failure() {
                if let Some(failure) = input.read_failure() {
                    exchange.outcome = failure;
                    return None;
                }
                exchange.outcome = ExchangeOutcome::Rejected;
                return self.reject(reader.get_mut(), status);
            }
            if !buffer && response.body.is_empty() && let Some(Content::Receive(mut take)) = response.stream {
                let (payload, mut cursor) = input.parts();
                let mut source = Intake::body(payload, idle, partial);
                let mut piece = Vec::new();
                response = loop {
                    piece.clear();
                    if !cursor.collect_piece(&mut source, &mut piece) {
                        if let Some((slot, _)) = idle && slot.parted(index) {
                            exchange.observer = None;
                            leave(slot, index, whole, draining, room::Stage::Pieces(take, cursor.pause(source.partial())), permits, reservation);
                            return None;
                        }
                        if let Some(failure) = source.phase.read_failure(ExchangeOutcome::BodyTimeout) {
                            exchange.outcome = failure;
                            return None;
                        }
                        exchange.outcome = ExchangeOutcome::Rejected;
                        return self.reject(reader.get_mut(), cursor.failure().unwrap_or("400 Bad Request"));
                    }
                    if let Some(reply) = take(UploadPiece { content: &piece, trailers: cursor.trailers() }) { break reply; }
                    if cursor.is_complete() { return self.reject(reader.get_mut(), "500 Internal Server Error"); }
                    if worker.is_some_and(|slot| slot.cancelled()) { return None; }
                };
                input = RequestBody::new(source.done(), cursor);
                if response.needs_upload() {
                    return self.reject(reader.get_mut(), "500 Internal Server Error");
                }
            }
            // spec/DUPLEX-RESPONSE.md. Only the reply a streaming handler
            // returns itself can keep the upload. HEAD has no content and
            // CONNECT has no reply to stream. Those fall through to a 500.
            if !buffer && !head_only && !tunnel {
                if response.is_duplex() {
                    // The unread upload does not force a close here. The
                    // producer must finish it before the reply can end.
                    let close = close || worker.is_some_and(|slot| slot.stopping());
                    // Check the whole head before any byte of it is sent.
                    let Some(envelope) = response.envelope(close, false, nominated, h.willing, h.legacy,
                                                            self.options.upgrade_protocol.as_deref()) else {
                        return self.reject(reader.get_mut(), "500 Internal Server Error");
                    };
                    let Some(Content::Duplex(produce)) = response.stream else { return None; };
                    exchange.replying = !worker.is_some_and(|slot| slot.cancelled());
                    if let Err(failure) = self.duplex(&mut input, produce, &envelope, !h.legacy, worker, &handed) {
                        exchange.outcome = failure;
                        return None;
                    }
                    exchange.outcome = ExchangeOutcome::Completed;
                    if close { break; }
                    continue;
                }
            }
            let close = outbound::request_close(close, input.is_complete()) != 0;
            let mut hinted = None;
            if response.hints.is_some() {
                // RFC 9112 §9.2. A 103 leaves this request outstanding. One
                // write budget covers every hint, every step between them and
                // the final response. A 100 Continue already used one slot.
                let mut output = Output::new(reader.get_mut(), self.options.write_timeout);
                let granted = h.expect && (h.mode == policy::Mode::Chunks || h.size > 0);
                let mut left = self.options.max_interim - granted as usize;
                let mut section = Vec::new();
                while let Some(next) = response.hints.take() {
                    if tunnel || left == 0 { return output.refuse("500 Internal Server Error"); }
                    left -= 1;
                    // RFC 9110 §15.2. An HTTP/1.0 client cannot take a 1xx
                    // response. Skip only the check and the write, as C# and
                    // Blood do. The dropped hint still spends a slot and the
                    // steps still share the budget. nginx also skips the 103
                    // below HTTP/1.1 (nginx 52f869b,
                    // src/http/ngx_http_header_filter_module.c lines 646-648).
                    if !h.legacy {
                        if response.hint_section(&mut section).is_none() {
                            return output.refuse("500 Internal Server Error");
                        }
                        // Go flushes each 1xx head before the handler goes on
                        // (server.go line 1318). After a failed or late write
                        // the boundary is unknown. Send nothing more.
                        if output.write_all(&section).and_then(|_| output.flush()).is_err() {
                            exchange.outcome = output.failure();
                            return None;
                        }
                    }
                    response = next();
                    if worker.is_some_and(|slot| slot.cancelled()) { return None; }
                    if output.budget.remaining() == 0 {
                        exchange.outcome = ExchangeOutcome::ResponseTimeout;
                        return None;
                    }
                }
                // A hint cannot be followed by a protocol switch.
                if response.switch.is_some() { return output.refuse("500 Internal Server Error"); }
                hinted = Some(output.budget);
            }
            // A duplex reply that could not start above. Its reader has
            // been retired, or the request can have no streamed content.
            if response.needs_upload() {
                return self.output(reader.get_mut(), hinted).refuse("500 Internal Server Error");
            }
            let stopping = worker.is_some_and(|slot| slot.stopping());
            if response.switch.is_some() {
                // CONNECT has already passed destination validation. Only a
                // matching Upgrade offer selects a protocol for other methods.
                let protocol = if eligible && !tunnel { self.options.upgrade_protocol.as_deref() } else { None };
                let Some(head) = response.switching_head(close, tunnel, protocol) else {
                    return self.reject(reader.get_mut(), "500 Internal Server Error");
                };
                // A valid owner can arrive after shutdown began (#14).
                // Preserve the existing refusal on the wire, but distinguish
                // it from a handler that offered an invalid switch.
                if stopping {
                    exchange.outcome = ExchangeOutcome::Cancelled;
                    return self.reject(reader.get_mut(), "500 Internal Server Error");
                }
                let result = response.switch?.run(reader, &head, self.options.handoff_timeout);
                exchange.outcome = result.err().unwrap_or(ExchangeOutcome::Completed);
                return result.ok();
            }
            // RFC 9112 §6.3. An ordinary 2xx would promise a tunnel with no owner.
            if tunnel && (200..300).contains(&response.status) {
                return self.reject(reader.get_mut(), "500 Internal Server Error");
            }
            // Another client may be waiting for this slot. Say so here.
            let close = close || stopping || tunnel || idle.is_some_and(|(slot, ready)| {
                slot.hand_over(|| index + 1 >= FAIR_REQUESTS
                    || reader.buffer().is_empty() && !ready(reader.get_ref(), 0))
            });
            let mut envelope = response.envelope(close, head_only, nominated, h.willing, h.legacy,
                                                 self.options.upgrade_protocol.as_deref());
            // Nothing has been sent yet, so a failure can still be a 500.
            if envelope.as_mut().is_some_and(|it| response.turn(it).is_err()) { envelope = None; }
            let Some(envelope) = envelope else {
                return self.output(reader.get_mut(), hinted).refuse("500 Internal Server Error");
            };
            exchange.replying = !worker.is_some_and(|slot| slot.cancelled());
            // Reading content, a 100 and a 103 all set timeouts of their own.
            if hinted.is_some() || h.mode == policy::Mode::Chunks || h.size > 0 { armed = Timers::default(); }
            let mut output = self.output(reader.get_mut(), hinted);
            output.whole = Some(&handed);
            // A producer writes as it goes and keeps its worker.
            if let (Some((slot, _)), false) = (idle, matches!(response.stream, Some(Content::Stream(..)))) {
                let mut reply = Reply { response, envelope, sent: 0, close, failed: false };
                match output.deliver(&mut reply, slot, false, &mut armed.write) {
                    Ok(true) => timers = armed,
                    Ok(false) => {
                        exchange.observer = None;
                        leave(slot, index, whole, draining, room::Stage::Reply(reply), permits, reservation);
                        return None;
                    }
                    Err(_) => {
                        exchange.outcome = if reply.failed { ExchangeOutcome::ApplicationFailed } else { output.failure() };
                        return None;
                    }
                }
                exchange.outcome = ExchangeOutcome::Completed;
                if close { break; }
                slot.recycle(whole);
                continue;
            }
            if let Err(failure) = response.send(output, envelope) {
                exchange.outcome = failure;
                return None;
            }
            exchange.outcome = ExchangeOutcome::Completed;
            if close { break; }
        }
        Some(())
    }
}
