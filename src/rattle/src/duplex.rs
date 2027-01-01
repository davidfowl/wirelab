//! #175. One scoped writer per participating connection. The reader
//! retains all parser state, buffered input and the original body limit.
use crate::{Duplex, ExchangeOutcome, Output, ResponseBody, ServerTransport, TimedRead};
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::sync::OnceLock;
use std::time::Duration;

// The writer borrows a duplicate TCP handle. The reader can interrupt
// it without acquiring a lock held across a blocking write.
impl TimedRead for &TcpStream {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.set_read_timeout(Some(timeout))
    }
}

impl ServerTransport for &TcpStream {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.set_write_timeout(Some(timeout))
    }

    fn flush_with_timeout(&mut self, _timeout: Duration) -> io::Result<()> { self.flush() }
}

struct Pair {
    socket: TcpStream,
    first: OnceLock<ExchangeOutcome>,
}

impl Pair {
    fn stop(&self, cause: ExchangeOutcome) {
        if self.first.set(cause).is_ok() {
            let _ = self.socket.shutdown(Shutdown::Both);
        }
    }

    fn active(&self) -> io::Result<()> {
        if self.first.get().is_some() { return Err(io::ErrorKind::BrokenPipe.into()); }
        Ok(())
    }
}

// Also unblock the sibling if an application callback unwinds.
struct Running<'a>(&'a Pair, bool);

impl Drop for Running<'_> {
    fn drop(&mut self) {
        if self.1 { self.0.stop(ExchangeOutcome::ApplicationFailed); }
    }
}

struct Upload<'a> {
    input: &'a mut dyn crate::request_body::Upload,
    pair: &'a Pair,
    late: ExchangeOutcome,
}

impl Read for Upload<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        self.pair.active()?;
        let result = self.input.pull(dst);
        if let Some(cause) = self.input.fault(self.late) { self.pair.stop(cause); }
        result
    }
}

impl Duplex<'_> {
    /// Finish the upload while another thread writes response segments.
    /// Both callbacks can borrow local storage. The reader must consume
    /// the whole body. A failure stops both directions, even if caught.
    /// TCP only. Application code must return promptly on I/O failure.
    pub fn parallel(&mut self, read: impl FnOnce(&mut dyn Read) -> io::Result<()>,
                    write: impl FnOnce(&mut dyn FnMut(&[u8]) -> io::Result<()>) -> io::Result<()> + Send)
                    -> io::Result<()> {
        if self.failed.is_some() || self.input.broken() { return Err(io::ErrorKind::BrokenPipe.into()); }
        // Keep failure latched on setup error or unwind. No new decoder,
        // byte queue or deadline is created at the split.
        self.failed = Some(ExchangeOutcome::ApplicationFailed);
        let pair = Pair { socket: self.input.socket().parallel_writer()?, first: OnceLock::new() };
        let budget = self.budget.clone();
        let late = self.late;
        let chunked = self.chunked;
        let result = std::thread::scope(|scope| {
            let shared = &pair;
            let writer = std::thread::Builder::new().spawn_scoped(scope, move || {
                let mut running = Running(shared, true);
                let mut socket = &shared.socket;
                let mut body = ResponseBody {
                    output: Output::with(&mut socket, budget, None),
                    remaining: None, chunked, failed: None,
                };
                let result = write(&mut |bytes| {
                    shared.active()?;
                    let sent = Duplex::segment(&mut body, bytes);
                    if let Some(cause) = body.failed {
                        shared.stop(if cause == ExchangeOutcome::ResponseTimeout { late } else { cause });
                    }
                    sent
                });
                running.1 = result.is_err();
                result
            })?;
            let received = {
                let mut running = Running(shared, true);
                let mut upload = Upload { input: self.input, pair: shared, late };
                let result = read(&mut upload);
                running.1 = result.is_err() || !upload.input.ended();
                result
            };
            let sent = writer.join().map_err(|_| io::ErrorKind::Other)?;
            received.and(sent)
        });
        if let Some(cause) = pair.first.get() {
            self.failed = Some(*cause);
            result?;
            return Err(io::ErrorKind::BrokenPipe.into());
        }
        result?;
        self.failed = None;
        Ok(())
    }
}
