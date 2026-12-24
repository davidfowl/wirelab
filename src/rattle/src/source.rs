//! Borrow an exact prefix or stream through EOF, with bounded read-ahead.
use crate::message;
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use std::io::{self, Read, Write};
use std::sync::atomic::{AtomicBool, Ordering};

/// The caller owns the source. A known length leaves any suffix unread.
/// With no length the client may read one byte past the configured cap.
pub struct ClientUpload<'a> {
    pub source: &'a mut (dyn Read + Send),
    pub length: Option<usize>,
}

impl ClientUpload<'_> {
    pub(super) fn send<W: Write>(self, writer: &mut W, limit: usize, expect: bool,
                                stopped: &AtomicBool) -> io::Result<()> {
        let chunked = self.length.is_none();
        let mut left = self.length.unwrap_or(limit);
        // One buffer for the size line, payload and trailing CRLF. Never
        // copy the payload or allocate a new buffer for the next chunk.
        const BLOCK: usize = 8192;
        const PREFIX: usize = 4 + 2;
        let mut bytes = [0u8; PREFIX + BLOCK + 2];
        let mut overhead = message::CHUNK_OVERHEAD - b"0\r\n\r\n".len();
        loop {
            if stopped.load(Ordering::Acquire) { return Err(io::ErrorKind::BrokenPipe.into()); }
            let window = outbound::source_window(chunked, left, BLOCK);
            if window == 0 { return Ok(()); }
            let n = match self.source.read(&mut bytes[PREFIX..PREFIX + window]) {
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                other => other?,
            };
            if stopped.load(Ordering::Acquire) { return Err(io::ErrorKind::BrokenPipe.into()); }
            if n > window || n > left { return Err(io::ErrorKind::InvalidData.into()); }
            if n == 0 {
                // RFC 9112 §§6.3, 7.1 and 8. Never terminate a failed
                // upload or consume another byte after a fixed prefix.
                if !chunked || (expect && left == limit) {
                    return Err(io::ErrorKind::UnexpectedEof.into());
                }
                return writer.write_all(b"0\r\n\r\n");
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
                overhead = overhead.checked_sub(PREFIX - start + 2).ok_or(io::ErrorKind::InvalidData)?;
                bytes[PREFIX - 2..PREFIX].copy_from_slice(b"\r\n");
                bytes[end..end + 2].copy_from_slice(b"\r\n");
                writer.write_all(&bytes[start..end + 2])?;
            } else {
                writer.write_all(&bytes[PREFIX..end])?;
            }
            left -= n;
        }
    }
}
