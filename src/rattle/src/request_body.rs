//! The application may stop at a prefix. Only the parser can certify the end.
use crate::{message, phase::{Budget, Phase, BODY_RATE_BYTES}, policy::Mode, room::Intake, shutdown, Fields, Output, ServerTransport, TimedRead};
use std::net::TcpStream;
use std::os::fd::AsRawFd;
use std::io::{self, BufRead, Read, Write};
use std::time::Duration;

// The capacity of the reader's buffer. A read this large goes past it.
const DIRECT_BYTES: usize = 8192;
// The most that a handler gets at once from Response::receive.
const PIECE_BYTES: usize = 65536;

/// Where a body comes from. A phase waits for a slow peer. An intake (room.rs)
/// can give the worker back instead.
pub(super) trait Source: BufRead {
    fn extend(&mut self, seconds: u64);
    /// Around each chunk line and trailer section.
    fn open(&mut self) -> io::Result<()> { Ok(()) }
    fn close(&mut self) {}
    /// Read content. Past the reader's buffer, if that is empty.
    fn direct(&mut self, dst: &mut [u8]) -> io::Result<usize>;
    /// Whether bytes are in the reader's buffer.
    fn holds(&self) -> bool;
}

impl<T: TimedRead> Source for Phase<'_, T> {
    fn extend(&mut self, seconds: u64) { Phase::extend(self, seconds); }
    fn direct(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.through_pauses(&mut |reader| reader.read(dst)) }
    fn holds(&self) -> bool { !self.reader.buffer().is_empty() }
}

impl<T: TimedRead> Source for Intake<'_, T> {
    fn extend(&mut self, seconds: u64) { Intake::extend(self, seconds); }
    fn open(&mut self) -> io::Result<()> { Intake::open(self) }
    fn close(&mut self) { Intake::close(self); }
    fn direct(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.input(&mut |reader| reader.read(dst)) }
    fn holds(&self) -> bool { Intake::holds(self) }
}

/// How far a body has been read. Holds nothing of the connection.
pub(super) struct Cursor {
    length: Option<usize>,
    left: usize,
    // Body content received so far.
    earned: u64,
    // A duplex reply shares one deadline between both directions. It is
    // fixed at the transfer, so the rest of the upload earns nothing.
    frozen: bool,
    chunks: message::Chunks,
    // The last chunk has come. Only trailers follow.
    ending: bool,
    trailers: Option<Fields>,
    failed: bool,
}

/// A body whose worker has left, with the bytes of an unfinished line.
pub(super) struct Paused {
    pub(super) cursor: Cursor,
    pub(super) partial: Vec<u8>,
}

/// Decoded input borrowed for the handler call. In streaming handlers
/// Request.body and Request.trailers stay empty. Use this reader for both.
pub struct RequestBody<'a, T = TcpStream> {
    source: Phase<'a, T>,
    cursor: Cursor,
    // The client waits for 100 Continue. The time to write it, and then for the body.
    grant: Option<(Duration, Duration)>,
    // The time to write an interim reply, or None for a client that takes none.
    interim: Option<Duration>,
}

impl Cursor {
    pub(super) fn new(head: &message::Head, limit: usize) -> Self {
        let length = if head.mode == Mode::Chunks { None } else { Some(head.size) };
        let mut chunks = message::Chunks::new(limit);
        chunks.plain = true;
        Self { length, left: length.unwrap_or(0), earned: 0, frozen: false, chunks, ending: false,
            trailers: if length == Some(0) { Some(Vec::new()) } else { None }, failed: false }
    }

    pub(super) fn is_complete(&self) -> bool { self.trailers.is_some() }

    /// The worker left before this step took anything. The next may retry.
    pub(super) fn pause(mut self, partial: Vec<u8>) -> Paused {
        self.failed = false;
        Paused { cursor: self, partial }
    }

    pub(super) fn failure(&self) -> Option<&'static str> {
        if !self.failed { None }
        else if self.chunks.too_large { Some("413 Content Too Large") }
        else if self.chunks.over_fields { Some("431 Request Header Fields Too Large") }
        else { Some("400 Bad Request") }
    }

    // Set the failure latch before reading. An error can consume a partial
    // line. Retrying from that position cannot restore the original framing.
    fn step<S: Source>(&mut self, source: &mut S, limit: usize, accept: impl FnOnce(&[u8])) -> io::Result<usize> {
        if self.failed { return Err(io::ErrorKind::InvalidData.into()); }
        if self.is_complete() || limit == 0 { return Ok(0); }
        self.failed = true;
        if self.left == 0 {
            if !self.ending {
                source.open()?;
                self.left = self.chunks.next(source).ok_or(io::ErrorKind::InvalidData)?;
                source.close();
                self.ending = self.left == 0;
            }
            if self.ending {
                source.open()?;
                let fields = message::read_trailers(source, &mut self.chunks.over_fields).ok_or(io::ErrorKind::InvalidData)?;
                source.close();
                self.trailers = Some(fields);
                self.failed = false;
                return Ok(0);
            }
        }
        let bytes = source.fill_buf()?;
        let n = bytes.len().min(self.left).min(limit);
        if n == 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        accept(&bytes[..n]);
        source.consume(n);
        self.received(source, n);
        self.failed = false;
        Ok(n)
    }

    // #101. Every 64 KiB of content moves the deadline one second, so an
    // honest slow upload can finish and a trickle gains nothing. A declared
    // length, chunk framing and trailers earn nothing.
    fn earn<S: Source>(&mut self, source: &mut S, count: usize) {
        let before = self.earned / BODY_RATE_BYTES;
        self.earned = self.earned.saturating_add(count as u64);
        let steps = self.earned / BODY_RATE_BYTES - before;
        if steps != 0 && !self.frozen { source.extend(steps); }
    }

    /// Read a whole body. Returns false on a fault, or if the worker must
    /// leave a slow peer. The source knows which.
    pub(super) fn collect_into<S: Source>(&mut self, source: &mut S, body: &mut Vec<u8>) -> bool {
        // Ask for twice what came last. A slow peer costs no large clearing.
        let mut window = DIRECT_BYTES;
        while !self.is_complete() {
            let taken = if self.left >= DIRECT_BYTES && body.len() >= DIRECT_BYTES {
                self.step_direct(source, window, body)
            } else {
                self.step(source, usize::MAX, |part| body.extend_from_slice(part))
            };
            let Ok(count) = taken else { return false; };
            window = (count * 2).clamp(DIRECT_BYTES, 8 * DIRECT_BYTES);
        }
        true
    }

    /// Read one piece of what has arrived. Only its first read can wait, so on
    /// a fault, or if the worker must leave a slow peer, `piece` is empty.
    pub(super) fn collect_piece<S: Source>(&mut self, source: &mut S, piece: &mut Vec<u8>) -> bool {
        while !self.is_complete() && piece.len() < PIECE_BYTES {
            // The line after a chunk may still be on its way.
            if !piece.is_empty() && (self.left == 0 || !source.holds()) { break; }
            let room = PIECE_BYTES - piece.len();
            let taken = if self.left >= DIRECT_BYTES && room >= DIRECT_BYTES {
                self.step_direct(source, room, piece)
            } else {
                self.step(source, room, |part| piece.extend_from_slice(part))
            };
            if taken.is_err() { return false; }
        }
        true
    }

    pub(super) fn trailers(&self) -> Option<&Fields> { self.trailers.as_ref() }

    // Take the line end after a chunk. With only that here, a read would go on to wait for
    // the next size, and a wait inside a read cannot be ended early. Returns true if it
    // is still to come.
    fn between<T: TimedRead>(&mut self, source: &mut Phase<'_, T>) -> bool {
        let owed = self.left == 0 && !self.ending && !self.failed && self.chunks.after_data;
        if !owed || !source.reader.buffer().starts_with(b"\r\n") { return owed; }
        source.consume(2);
        self.chunks.after_data = false;
        false
    }

    // Content of a large body, without a copy through the reader's buffer.
    fn step_direct<S: Source>(&mut self, source: &mut S, window: usize, body: &mut Vec<u8>) -> io::Result<usize> {
        if self.failed { return Err(io::ErrorKind::InvalidData.into()); }
        self.failed = true;
        let start = body.len();
        body.resize(start + window.min(self.left), 0);
        let taken = source.direct(&mut body[start..]);
        body.truncate(start + taken.as_ref().map_or(0, |count| *count));
        let n = taken?;
        if n == 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        self.received(source, n);
        self.failed = false;
        Ok(n)
    }

    fn received<S: Source>(&mut self, source: &mut S, count: usize) {
        self.earn(source, count);
        self.left -= count;
        if self.left == 0 && self.length.is_some() { self.trailers = Some(Vec::new()); }
    }

    pub(super) fn swap_trailers(&mut self, trailers: &mut Fields) {
        if let Some(fields) = &mut self.trailers { std::mem::swap(fields, trailers); }
    }
}

impl<'a, T: TimedRead> RequestBody<'a, T> {
    pub(super) fn new(source: Phase<'a, T>, cursor: Cursor) -> Self { Self { source, cursor, grant: None, interim: None } }
    /// Leave 100 Continue to the first read.
    pub(super) fn waiting(mut self, write: Duration, body: Duration) -> Self { self.grant = Some((write, body)); self }
    pub(super) fn informed(mut self, write: Duration) -> Self { self.interim = Some(write); self }
    pub(super) fn parts(self) -> (Phase<'a, T>, Cursor) { (self.source, self.cursor) }

    pub(super) fn failure(&self) -> Option<&'static str> { self.cursor.failure() }

    pub fn content_length(&self) -> Option<usize> { self.cursor.length }
    pub fn is_complete(&self) -> bool { self.cursor.is_complete() }
    pub fn trailers(&self) -> Option<&Fields> { self.cursor.trailers.as_ref() }

    pub(super) fn read_failure(&self) -> Option<crate::ExchangeOutcome> {
        self.source.read_failure(crate::ExchangeOutcome::BodyTimeout)
    }
}

impl<T: ServerTransport> RequestBody<'_, T> {
    /// Tell a client that waits to send its body. The body's time starts here.
    pub(super) fn granted(&mut self) -> io::Result<()> {
        let Some((write, body)) = self.grant.take() else { return Ok(()); };
        let mut output = Output::new(self.source.socket(), write);
        let result = output.write_all(b"HTTP/1.1 100 Continue\r\n\r\n").and_then(|_| output.flush());
        self.source.budget = Budget::start(body);
        if let Err(error) = &result {
            self.cursor.failed = true;
            self.source.read_error = Some(error.kind());
        }
        result
    }

    /// For Proxy. Something else may have been cut short on this connection, so the
    /// server sends nothing more.
    pub(crate) fn cut(&mut self) {
        self.cursor.failed = true;
        self.source.read_error = Some(io::ErrorKind::BrokenPipe);
    }

    fn step(&mut self, limit: usize, accept: impl FnOnce(&[u8])) -> io::Result<usize> {
        if !self.is_complete() { self.granted()?; }
        self.cursor.step(&mut self.source, limit, accept)
    }

    /// Validate and discard unread bytes under the body deadline. Drained
    /// bytes earn time like any others.
    pub fn drain(&mut self) -> io::Result<()> {
        while !self.is_complete() { self.step(usize::MAX, |_| {})?; }
        Ok(())
    }
}

impl RequestBody<'_, TcpStream> {
    /// A second handle on the client's connection and the time to write to it. None for
    /// a client that takes no interim reply.
    pub(crate) fn informs(&self) -> io::Result<Option<(TcpStream, Duration)>> {
        match self.interim {
            Some(write) => Ok(Some((self.source.transport().try_clone()?, write))),
            None => Ok(None),
        }
    }

    /// The client's socket. It stays open for as long as the reply is written.
    pub(crate) fn descriptor(&self) -> i32 { self.source.transport().as_raw_fd() }

    /// Wait until a read has something to work with, or until `bell` rings. It takes
    /// nothing, so a caller that gives up can still answer the client. Returns false for the bell.
    pub(crate) fn ready(&mut self, bell: i32) -> io::Result<bool> {
        if self.is_complete() { return Ok(true); }
        self.granted()?;
        loop {
            let between = self.cursor.between(&mut self.source);
            // Out of time, the read finds that out as well and reports it.
            let left = self.source.budget.remaining();
            if self.source.holds() || left == 0 { return Ok(true); }
            let millis = u32::try_from(left.div_ceil(1_000_000)).unwrap_or(u32::MAX).min(i32::MAX as u32);
            shutdown::poll_either(self.source.transport().as_raw_fd(), bell, millis);
            if shutdown::poll_read(bell, 0) > 0 { return Ok(false); }
            if shutdown::poll_read(self.source.transport().as_raw_fd(), 0) != 0 {
                // The next read finds an end or an error again.
                if !between || self.source.fill_buf().map_or(true, |bytes| bytes.is_empty()) { return Ok(true); }
            }
        }
    }
}

// spec/DUPLEX-RESPONSE.md. The same cursor, limit and failure latch go on
// into a duplex producer. The transport type is erased there.
pub(super) trait Upload {
    fn pull(&mut self, dst: &mut [u8]) -> io::Result<usize>;
    fn finish(&mut self) -> io::Result<()>;
    fn length(&self) -> Option<usize>;
    fn ended(&self) -> bool;
    fn fields(&self) -> Option<&Fields>;
    fn broken(&self) -> bool;
    fn fault(&self, late: crate::ExchangeOutcome) -> Option<crate::ExchangeOutcome>;
    fn socket(&mut self) -> &mut dyn crate::ServerTransport;
    fn share_deadline(&mut self, write: std::time::Duration) -> (crate::phase::Budget, bool);
}

impl<T: crate::ServerTransport> Upload for RequestBody<'_, T> {
    fn pull(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.read(dst) }
    fn finish(&mut self) -> io::Result<()> { self.drain() }
    fn length(&self) -> Option<usize> { self.cursor.length }
    fn ended(&self) -> bool { self.is_complete() }
    fn fields(&self) -> Option<&Fields> { self.cursor.trailers.as_ref() }
    fn broken(&self) -> bool { self.cursor.failed }

    // A deadline or a transport error, else a request the parser refused.
    // EOF inside the body is a truncated request (RFC 9112 §8).
    fn fault(&self, late: crate::ExchangeOutcome) -> Option<crate::ExchangeOutcome> {
        if !self.cursor.failed { return None; }
        Some(self.source.read_failure(late).unwrap_or(crate::ExchangeOutcome::Rejected))
    }

    fn socket(&mut self) -> &mut dyn crate::ServerTransport { self.source.socket() }

    fn share_deadline(&mut self, write: std::time::Duration) -> (crate::phase::Budget, bool) {
        // The deadline here includes any time the upload has earned (#101).
        self.cursor.frozen = true;
        self.source.share_deadline(write)
    }
}

impl<T: ServerTransport> Read for RequestBody<'_, T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        self.step(dst.len(), |part| dst[..part.len()].copy_from_slice(part))
    }
}
