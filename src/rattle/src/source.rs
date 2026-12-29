//! Borrow an exact prefix or stream through EOF, with bounded read-ahead.
use crate::{message, Fields, Response};
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicBool, Ordering};

// This profile admits extension metadata and three defined trailer fields.
// The application owns the meaning of any extension it puts here.
pub(crate) fn trailer_name(name: &str) -> bool {
    (name.len() > 2 && name.as_bytes()[..2].eq_ignore_ascii_case(b"x-"))
        || name.eq_ignore_ascii_case("content-digest")
        || name.eq_ignore_ascii_case("repr-digest")
        || name.eq_ignore_ascii_case("server-timing")
}

/// The caller owns the source. A known length leaves any suffix unread.
/// With no length the client may read one byte past the configured cap.
pub struct ClientUpload<'a> {
    pub source: &'a mut (dyn Read + Send),
    pub length: Option<usize>,
    /// Send trailer fields after a chunked upload. Not allowed with a length.
    pub trailers: Option<ClientTrailers<'a>>,
}

/// Trailer fields for an upload, such as a digest of it. The client announces
/// `names` before the content and calls `read` once, after the source has ended.
/// `read` may leave out a name and may repeat one, but any other field fails the
/// upload. Each name is an X- field, Content-Digest, Repr-Digest or Server-Timing.
/// A server may ignore trailers.
pub struct ClientTrailers<'a> {
    pub names: &'a [&'a str],
    pub read: &'a mut (dyn FnMut() -> io::Result<Fields> + Send),
}

fn announced(names: &[&str], name: &str) -> bool { names.iter().any(|known| known.eq_ignore_ascii_case(name)) }

impl ClientTrailers<'_> {
    // The value of the Trailer field. A name announced twice says nothing
    // more, so it is taken for a mistake.
    pub(super) fn announce(&self) -> Option<String> {
        if self.names.is_empty() || self.names.len() > message::MAX_FIELDS { return None; }
        for (i, name) in self.names.iter().enumerate() {
            if !trailer_name(name) || !name.bytes().all(message::token) || announced(&self.names[..i], name) { return None; }
        }
        Some(self.names.join(", "))
    }

    // Add the whole trailer section to the last chunk. A bad field fails
    // before any of it is sent, so the server never sees a complete request.
    fn stage(self, end: &mut Vec<u8>) -> io::Result<()> {
        let fields = (self.read)()?;
        let start = end.len();
        if fields.len() > message::MAX_FIELDS { return Err(io::ErrorKind::InvalidInput.into()); }
        for (name, value) in &fields {
            if !announced(self.names, name) { return Err(io::ErrorKind::InvalidInput.into()); }
            Response::append_field(end, name, value, start).ok_or(io::ErrorKind::InvalidInput)?;
        }
        if end.len() - start + 2 > message::SECTION { return Err(io::ErrorKind::InvalidInput.into()); }
        Ok(())
    }
}

// Tells a failed write from a failed source.
struct Peer<'a, W> { writer: &'a mut W, failed: bool }

impl<W: Write> Write for Peer<'_, W> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let sent = self.writer.write(bytes);
        self.failed |= matches!(&sent, Ok(0)) || sent.as_ref().is_err_and(|error| error.kind() != io::ErrorKind::Interrupted);
        sent
    }
    fn flush(&mut self) -> io::Result<()> { self.writer.flush() }
}

/// How far an upload has come. One that was paused goes on from here.
pub(crate) struct Progress { chunked: bool, left: usize, limit: usize, overhead: usize, expect: bool }

/// The rest of an upload whose reply has already begun, with the way to the peer.
pub(crate) struct Unsent<W> { pub(crate) writer: W, pub(crate) progress: Progress }

/// What another thread asks of an upload: to give up, or to leave the rest for later.
#[derive(Clone, Copy)]
pub(crate) struct Orders<'a> { pub(crate) stopped: &'a AtomicBool, pub(crate) paused: Option<&'a AtomicBool> }

impl<W: Write> Unsent<W> {
    /// Send what is left. A failure closes both ways, so the reply cannot look whole.
    pub(crate) fn finish(mut self, source: &mut dyn Read, abort: fn(&W)) -> io::Result<()> {
        let never = AtomicBool::new(false);
        let sent = self.progress.advance(source, None, &mut self.writer, Orders { stopped: &never, paused: None });
        if sent.is_err() { abort(&self.writer); }
        sent.map(|_| ())
    }
}

impl ClientUpload<'_> {
    // Returns the rest if it was paused.
    pub(super) fn send<W: Write>(self, writer: &mut W, limit: usize, expect: bool,
                                orders: Orders<'_>, failed: &AtomicBool) -> io::Result<Option<Progress>> {
        let mut writer = Peer { writer, failed: false };
        let mut progress = Progress {
            chunked: self.length.is_none(), left: self.length.unwrap_or(limit), limit,
            overhead: message::CHUNK_OVERHEAD - b"0\r\n\r\n".len(), expect,
        };
        let sent = progress.advance(self.source, self.trailers, &mut writer, orders);
        // Without a failed write it was the source. After a stop nobody asks.
        if sent.is_err() && !writer.failed && !orders.stopped.load(Ordering::Acquire) { failed.store(true, Ordering::Release); }
        Ok(if sent? { None } else { Some(progress) })
    }
}

impl Progress {
    // Returns false if it was paused, between two pieces.
    fn advance<W: Write>(&mut self, source: &mut dyn Read, trailers: Option<ClientTrailers<'_>>, writer: &mut W, orders: Orders<'_>) -> io::Result<bool> {
        let stopped = orders.stopped;
        let chunked = self.chunked;
        // One buffer for the size line, payload and trailing CRLF. Never
        // copy the payload or allocate a new buffer for the next chunk.
        const BLOCK: usize = 8192;
        const PREFIX: usize = 4 + 2;
        let mut bytes = [0u8; PREFIX + BLOCK + 2];
        loop {
            if stopped.load(Ordering::Acquire) { return Err(io::ErrorKind::BrokenPipe.into()); }
            let window = outbound::source_window(chunked, self.left, BLOCK);
            if window == 0 { return Ok(true); }
            if orders.paused.is_some_and(|it| it.load(Ordering::Acquire)) { return Ok(false); }
            let n = match source.read(&mut bytes[PREFIX..PREFIX + window]) {
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                other => other?,
            };
            if stopped.load(Ordering::Acquire) { return Err(io::ErrorKind::BrokenPipe.into()); }
            if n > window || n > self.left { return Err(io::ErrorKind::InvalidData.into()); }
            if n == 0 {
                // RFC 9112 §§6.3, 7.1 and 8. Never terminate a failed
                // upload or consume another byte after a fixed prefix.
                if !chunked || (self.expect && self.left == self.limit) {
                    return Err(io::ErrorKind::UnexpectedEof.into());
                }
                let Some(trailers) = trailers else { return writer.write_all(b"0\r\n\r\n").map(|_| true); };
                let mut end = b"0\r\n".to_vec();
                trailers.stage(&mut end)?;
                if stopped.load(Ordering::Acquire) { return Err(io::ErrorKind::BrokenPipe.into()); }
                end.extend_from_slice(b"\r\n");
                return writer.write_all(&end).map(|_| true);
            }
            let end = PREFIX + n;
            if chunked {
                let mut start = PREFIX - 2;
                let mut size = n;
                while size > 0 {
                    start -= 1;
                    bytes[start] = b"0123456789abcdef"[size % 16];
                    size /= 16;
                }
                // Keep the same metadata budget as the reader. Tiny
                // chunks can exhaust it before the payload reaches its cap.
                self.overhead = self.overhead.checked_sub(PREFIX - start + 2).ok_or(io::ErrorKind::InvalidData)?;
                bytes[PREFIX - 2..PREFIX].copy_from_slice(b"\r\n");
                bytes[end..end + 2].copy_from_slice(b"\r\n");
                // A larger limit has room for any number of chunks, as when we read.
                if self.limit > message::MAX_BODY { self.overhead = message::earn(self.overhead, n); }
                writer.write_all(&bytes[start..end + 2])?;
            } else {
                writer.write_all(&bytes[PREFIX..end])?;
            }
            self.left -= n;
        }
    }
}
