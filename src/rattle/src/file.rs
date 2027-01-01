//! A reply made from part of an open file (#417). See "Can a handler reply
//! with a file?" in spec/CONNECTIONS.md.
use super::{Envelope, ExchangeOutcome, Output, ServerTransport, shutdown::os_error};
use std::fs::File;
use std::io::{self, Write};
use std::os::fd::{AsRawFd, RawFd};
use std::os::unix::fs::FileExt;
use std::sync::Arc;

#[cfg(not(feature = "contracts"))]
use super::shutdown::linux;
#[cfg(feature = "contracts")]
use std::os::linux;

// The kernel starts a new wait for the client with each 64 KiB of a call, so
// one call must not take the whole file.
const STEP: usize = 256 * 1024;
const BLOCK: usize = 64 * 1024;

// MSG_NOSIGNAL and MSG_MORE of send(2).
const MORE_FOLLOWS: u32 = 0x4000 | 0x8000;

const EINVAL: i32 = 22;
const ENOSYS: i32 = 38;

pub(super) struct FilePart {
    // The last reply that shares the file closes it.
    file: Arc<File>,
    at: u64,
    pub(super) left: usize,
    // What follows the content. None until the head is ready.
    end: Option<Vec<u8>>,
    copies: bool,
    // The file could not give what the head promised.
    pub(super) broken: bool,
}

impl FilePart {
    pub(super) fn new(file: Arc<File>, at: u64, left: usize) -> Self {
        Self { file, at, left, end: None, copies: false, broken: false }
    }

    // The first call checks the file and completes the head. The next one
    // comes after the content. It leaves the end of a chunked reply, if any.
    pub(super) fn turn(&mut self, envelope: &mut Envelope) -> io::Result<bool> {
        if let Some(end) = &mut self.end {
            if end.is_empty() || !envelope.send_body { return Ok(false); }
            envelope.head.clear();
            envelope.end = std::mem::take(end);
            return Ok(true);
        }
        let about = self.file.metadata()?;
        if !about.is_file() { return Err(io::ErrorKind::InvalidInput.into()); }
        let size = about.len();
        if self.at.checked_add(self.left as u64).map_or(true, |end| end > size) {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        if !envelope.send_body { self.left = 0; }
        let mut end = std::mem::take(&mut envelope.end);
        // RFC 9112 §7.1. The whole content is one chunk.
        if !end.is_empty() && self.left != 0 {
            write!(envelope.head, "{:x}\r\n", self.left)?;
            end.splice(..0, *b"\r\n");
        }
        self.end = Some(end);
        Ok(true)
    }

    // Whether the end is out too, or there is none.
    pub(super) fn finished(&self) -> bool { self.left == 0 && self.end.as_ref().is_some_and(Vec::is_empty) }

    // Send what the client takes now, by one call.
    pub(super) fn send(&mut self, socket: &mut dyn ServerTransport) -> io::Result<usize> {
        let sent = match socket.direct() {
            Some(socket) if !self.copies => send(socket, &self.file, self.at, self.left.min(STEP)),
            _ => Err(io::ErrorKind::Unsupported.into()),
        };
        let sent = match sent {
            Err(error) if error.kind() == io::ErrorKind::Unsupported => self.copy(socket)?,
            Ok(0) => {
                self.broken = true;
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            other => other?,
        };
        self.at += sent as u64;
        self.left -= sent;
        Ok(sent)
    }

    fn copy(&mut self, socket: &mut dyn ServerTransport) -> io::Result<usize> {
        self.copies = true;
        let mut block = vec![0; self.left.min(BLOCK)];
        let count = match self.file.read_at(&mut block, self.at) {
            Err(error) if error.kind() == io::ErrorKind::Interrupted => return Err(error),
            Ok(0) | Err(_) => {
                self.broken = true;
                return Err(io::ErrorKind::UnexpectedEof.into());
            }
            Ok(count) => count,
        };
        match socket.write(&block[..count]) {
            Ok(0) => Err(io::ErrorKind::WriteZero.into()),
            other => other,
        }
    }
}

impl Output<'_> {
    pub(super) fn send_file(&mut self, head: &[u8], part: &mut FilePart) -> Result<(), ExchangeOutcome> {
        let mut sent = 0;
        while sent < head.len() {
            let result = self.budget.wait()
                .and_then(|left| self.socket.write_timeout(left))
                .and_then(|_| send_head(self.socket, &head[sent..]))
                .and_then(|count| self.budget.wait().map(|_| count));
            match result {
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Ok(0) | Err(_) => return Err(self.failure()),
                Ok(count) => sent += count,
            }
        }
        while part.left > 0 {
            let result = self.budget.wait()
                .and_then(|left| self.socket.write_timeout(left))
                .and_then(|_| part.send(self.socket))
                .and_then(|_| {
                    if part.finished() { self.hand_over(); }
                    self.budget.wait()
                });
            match result {
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(_) if part.broken => return Err(ExchangeOutcome::ApplicationFailed),
                Err(_) => return Err(self.failure()),
                Ok(_) => {}
            }
        }
        Ok(())
    }
}

/// Send the head and say that the file follows. Otherwise the head leaves in a
/// packet of its own, and the client wakes up once for it and once for the file.
pub(super) fn send_head(socket: &mut dyn ServerTransport, head: &[u8]) -> io::Result<usize> {
    let Some(direct) = socket.direct() else { return socket.write(head); };
    let result = linux::sendto(direct as u32, head, MORE_FOLLOWS, None, 0);
    if result >= 0 { Ok(result as usize) } else { Err(os_error(result)) }
}

/// `Unsupported` if the kernel cannot send this file to a socket.
fn send(socket: RawFd, file: &File, at: u64, count: usize) -> io::Result<usize> {
    let mut offset = at.to_ne_bytes();
    let result = linux::sendfile(socket as u32, file.as_raw_fd() as u32, Some(&mut offset), count);
    if result >= 0 { return Ok(result as usize); }
    let error = os_error(result);
    if matches!(error.raw_os_error(), Some(EINVAL | ENOSYS)) { return Err(io::ErrorKind::Unsupported.into()); }
    Err(error)
}
