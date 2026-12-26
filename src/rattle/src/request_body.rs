//! The application may stop at a prefix. Only the parser can certify the end.
use crate::{message, phase::{Phase, BODY_RATE_BYTES}, policy::Mode, Fields, TimedRead};
use std::net::TcpStream;
use std::io::{self, BufRead, Read};

/// Decoded input borrowed for the handler call. In streaming handlers
/// Request.body and Request.trailers stay empty. Use this reader for both.
pub struct RequestBody<'a, T = TcpStream> {
    source: Phase<'a, T>,
    length: Option<usize>,
    left: usize,
    // Body content received so far.
    received: u64,
    // A duplex reply shares one deadline between both directions. It is
    // fixed at the transfer, so the rest of the upload earns nothing.
    frozen: bool,
    chunks: message::Chunks,
    trailers: Option<Fields>,
    failed: bool,
}

impl<'a, T: TimedRead> RequestBody<'a, T> {
    pub(super) fn new(source: Phase<'a, T>, head: &message::Head, limit: usize) -> Self {
        let length = if head.mode == Mode::Chunks { None } else { Some(head.size) };
        let mut chunks = message::Chunks::new(limit);
        chunks.plain = true;
        Self { source, length, left: length.unwrap_or(0), received: 0, frozen: false, chunks,
            trailers: if length == Some(0) { Some(Vec::new()) } else { None }, failed: false }
    }

    pub fn content_length(&self) -> Option<usize> { self.length }
    pub fn is_complete(&self) -> bool { self.trailers.is_some() }
    pub fn trailers(&self) -> Option<&Fields> { self.trailers.as_ref() }

    pub(super) fn read_failure(&self) -> Option<crate::ExchangeOutcome> {
        self.source.read_failure(crate::ExchangeOutcome::BodyTimeout)
    }

    pub(super) fn failure(&self) -> Option<&'static str> {
        if !self.failed { None }
        else if self.chunks.too_large { Some("413 Content Too Large") }
        else if self.chunks.over_fields { Some("431 Request Header Fields Too Large") }
        else { Some("400 Bad Request") }
    }

    // Set the failure latch before reading. An error can consume a partial
    // line. Retrying from that position cannot restore the original framing.
    fn step(&mut self, limit: usize, accept: impl FnOnce(&[u8])) -> io::Result<usize> {
        if self.failed { return Err(io::ErrorKind::InvalidData.into()); }
        if self.is_complete() || limit == 0 { return Ok(0); }
        self.failed = true;
        if self.left == 0 {
            self.left = self.chunks.next(&mut self.source).ok_or(io::ErrorKind::InvalidData)?;
            if self.left == 0 {
                let fields = message::read_trailers(&mut self.source, &mut self.chunks.over_fields).ok_or(io::ErrorKind::InvalidData)?;
                self.trailers = Some(fields);
                self.failed = false;
                return Ok(0);
            }
        }
        let bytes = self.source.fill_buf()?;
        let n = bytes.len().min(self.left).min(limit);
        if n == 0 { return Err(io::ErrorKind::UnexpectedEof.into()); }
        accept(&bytes[..n]);
        self.source.consume(n);
        self.earn(n);
        self.left -= n;
        if self.left == 0 && self.length.is_some() { self.trailers = Some(Vec::new()); }
        self.failed = false;
        Ok(n)
    }

    // #101. Every 64 KiB of content moves the deadline one second, so an
    // honest slow upload can finish and a trickle gains nothing. A declared
    // length, chunk framing and trailers earn nothing.
    fn earn(&mut self, count: usize) {
        let before = self.received / BODY_RATE_BYTES;
        self.received = self.received.saturating_add(count as u64);
        let steps = self.received / BODY_RATE_BYTES - before;
        if steps != 0 && !self.frozen { self.source.extend(steps); }
    }

    /// Validate and discard unread bytes under the body deadline. Drained
    /// bytes earn time like any others.
    pub fn drain(&mut self) -> io::Result<()> {
        while !self.is_complete() { self.step(usize::MAX, |_| {})?; }
        Ok(())
    }

    pub(super) fn collect_into(&mut self, body: &mut Vec<u8>, trailers: &mut Fields) -> bool {
        while !self.is_complete() {
            if self.step(usize::MAX, |part| body.extend_from_slice(part)).is_err() { return false; }
        }
        if let Some(fields) = &mut self.trailers { std::mem::swap(fields, trailers); }
        true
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
    fn length(&self) -> Option<usize> { self.length }
    fn ended(&self) -> bool { self.is_complete() }
    fn fields(&self) -> Option<&Fields> { self.trailers.as_ref() }
    fn broken(&self) -> bool { self.failed }

    // A deadline or a transport error, else a request the parser refused.
    // EOF inside the body is a truncated request (RFC 9112 §8).
    fn fault(&self, late: crate::ExchangeOutcome) -> Option<crate::ExchangeOutcome> {
        if !self.failed { return None; }
        Some(self.source.read_failure(late).unwrap_or(crate::ExchangeOutcome::Rejected))
    }

    fn socket(&mut self) -> &mut dyn crate::ServerTransport { self.source.socket() }

    fn share_deadline(&mut self, write: std::time::Duration) -> (crate::phase::Budget, bool) {
        // The deadline here includes any time the upload has earned (#101).
        self.frozen = true;
        self.source.share_deadline(write)
    }
}

impl<T: TimedRead> Read for RequestBody<'_, T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        self.step(dst.len(), |part| dst[..part.len()].copy_from_slice(part))
    }
}
