//! HTTPS for the clients of http11, on the rustls of src/tls. It is a crate of its own,
//! because a program that uses it calls foreign code and has no verdict. See spec/TLS.md.
#[cfg(feature = "contracts")]
mod ffi;
#[cfg(not(feature = "contracts"))]
use http11_tls_safe as ffi;

use http11::{AsyncClientHosts, AsyncClientPool, ClientConnect, ClientHosts, ClientLayer, ClientPoolOptions, ClientTransport, Connector, LayerState, LayeredSocket, TimedRead};
use std::cell::Cell;
use std::io::{self, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

// The largest record: a head, 2^14 bytes and what TLS 1.2 may add (RFC 5246 section 6.2.3).
const RECORD: usize = 5 + (1 << 14) + 2048;
// Content that one write takes at most.
const PIECE: usize = 1 << 16;
// What an idle connection may bring besides content, such as tickets.
const MAX_IDLE: usize = 1 << 16;

/// The roots to trust, the sessions to resume, and the host if there is only one. The
/// certificate and the name are always checked. Clones share the sessions.
#[derive(Clone)]
pub struct ClientTls { client: Arc<ffi::Client>, one: bool }

impl ClientTls {
    /// For connections to one host, by name or IP address. `roots` is PEM, and without it the
    /// system's roots count.
    pub fn new(host: &str, roots: Option<&[u8]>) -> io::Result<Self> {
        if host.is_empty() { return Err(io::ErrorKind::InvalidInput.into()); }
        Self::make(host, roots)
    }

    /// Each connection names its own host. A session is resumed for the same name only.
    pub fn many(roots: Option<&[u8]>) -> io::Result<Self> { Self::make("", roots) }

    fn make(host: &str, roots: Option<&[u8]>) -> io::Result<Self> {
        let client = ffi::client(host, roots.is_some(), roots.unwrap_or(&[]));
        let why = ffi::client_error(&client);
        if !why.is_empty() { return Err(io::Error::new(io::ErrorKind::InvalidInput, text(why))); }
        Ok(Self { client: Arc::new(client), one: !host.is_empty() })
    }

    /// Do the handshake on a connected socket, such as a tunnel through a proxy. It has `limit`
    /// for all of it. The socket closes if this fails.
    pub fn over(&self, socket: TcpStream, limit: Duration) -> io::Result<TlsTransport> { self.shake("", socket, limit) }

    /// The same with the host, for `many`.
    pub fn over_to(&self, host: &str, socket: TcpStream, limit: Duration) -> io::Result<TlsTransport> { self.shake(host, socket, limit) }

    /// A client for many hosts over HTTPS, made of `many`. A port that is not given is 443.
    /// `connect` says how to reach a host, as in `ClientHosts::new`. The handshake has `limit`.
    pub fn hosts(self, most: usize, options: ClientPoolOptions, limit: Duration,
                 connect: impl Fn(&str, u16) -> io::Result<ClientConnect> + Send + Sync + 'static) -> io::Result<ClientHosts<TlsTransport>> {
        let connector = move |host: &str, port: u16| -> io::Result<Connector<TlsTransport>> {
            let to = connect(host, port)?;
            let (tls, host) = (self.clone(), host.to_owned());
            Ok(Box::new(move || tls.over_to(&host, to.open()?, limit)))
        };
        Ok(ClientHosts::new(most, options, connector)?.default_port(443))
    }

    /// The same for a program that must not block. `connect` may not wait, and its limit covers
    /// the handshake.
    pub fn async_hosts(self, most: usize, options: ClientPoolOptions,
                       connect: impl Fn(&str, u16) -> io::Result<ClientConnect> + Send + 'static) -> io::Result<AsyncClientHosts> {
        AsyncClientHosts::layered(most, options, 443, Box::new(self), connect)
    }

    /// A pool that holds no thread for a request. The certificate must have the host of `new`, or
    /// with `many` the one in `authority`. The limit of `target` covers the handshake.
    pub fn async_pool(self, authority: &str, target: ClientConnect, options: ClientPoolOptions) -> io::Result<AsyncClientPool> {
        AsyncClientPool::layered(authority, target, Box::new(self), options)
    }

    fn begin(&self, host: &str, socket: TcpStream, blocks: bool) -> io::Result<Shared> {
        let tls = ffi::connection(&self.client, host);
        if !ffi::good(&tls) { return Err(io::Error::new(io::ErrorKind::InvalidInput, "TLS: the host is not a name or an address")); }
        Ok(Shared {
            socket,
            blocks,
            session: Mutex::new(Session { tls, held: Vec::new() }),
            sending: Mutex::new(Sending { out: Vec::new(), at: 0, owed: 0 }),
            write_limit: AtomicU64::new(0),
        })
    }

    fn shake(&self, host: &str, socket: TcpStream, limit: Duration) -> io::Result<TlsTransport> {
        let shared = self.begin(host, socket, true)?;
        shared.write_limit.store(nanos(limit), Ordering::Release);
        let mut it = TlsTransport { shared: Arc::new(shared), limit: Cell::new(limit), armed: Cell::new(Duration::ZERO), room: vec![0; RECORD] };
        it.shared.socket.set_nodelay(true)?;
        let start = Instant::now();
        loop {
            let state = ffi::shaking(&it.shared.session().tls);
            // The last flight goes out even if nothing is left to read.
            it.shared.push(&mut it.shared.sending(), Some(limit.saturating_sub(start.elapsed())))?;
            match state {
                0 => return Ok(it),
                1 => it.fetch(limit.saturating_sub(start.elapsed()))?,
                _ => return Err(it.shared.session().failure()),
            }
        }
    }
}

fn nanos(it: Duration) -> u64 { u64::try_from(it.as_nanos()).unwrap_or(u64::MAX) }
fn text(bytes: &[u8]) -> String { format!("TLS: {}", String::from_utf8_lossy(bytes)) }
fn waits(error: &io::Error) -> bool { matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) }

struct Session {
    tls: ffi::Connection,
    // Arrived, and TLS did not take it because content waits.
    held: Vec<u8>,
}

impl Session {
    // The kind of a connection that ended, because it is of no more use.
    fn failure(&self) -> io::Error {
        let mut room = [0; 400];
        let used = usize::try_from(ffi::error(&self.tls, &mut room)).unwrap_or(0).min(400);
        io::Error::new(io::ErrorKind::ConnectionAborted, text(&room[..used]))
    }

    // Give TLS what arrived. It takes some, unless content waits.
    fn feed(&mut self) -> io::Result<()> {
        let taken = ffi::put(&mut self.tls, &self.held);
        let Ok(taken) = usize::try_from(taken) else { return Err(self.failure()); };
        if taken == 0 { return Err(io::Error::new(io::ErrorKind::ConnectionAborted, "TLS took no bytes")); }
        self.held.drain(..taken.min(self.held.len()));
        Ok(())
    }

    // None if more bytes have to arrive.
    fn read(&mut self, dst: &mut [u8]) -> io::Result<Option<usize>> {
        loop {
            let count = ffi::read(&mut self.tls, dst);
            if let Ok(count) = usize::try_from(count) { return Ok(Some(count)); }
            if count != ffi::more() { return Err(self.failure()); }
            if self.held.is_empty() { return Ok(None); }
            self.feed()?;
        }
    }
}

// Whoever has this may write to the socket.
struct Sending {
    // Encrypted. What is before `at` has gone.
    out: Vec<u8>,
    at: usize,
    // Content in `out` that the caller still offers, because we said that it would block.
    owed: usize,
}

struct Shared {
    socket: TcpStream,
    // Otherwise nobody here may wait.
    blocks: bool,
    // Never held while something waits.
    session: Mutex<Session>,
    sending: Mutex<Sending>,
    write_limit: AtomicU64,
}

impl Shared {
    fn session(&self) -> MutexGuard<'_, Session> { self.session.lock().unwrap() }
    fn sending(&self) -> MutexGuard<'_, Sending> { self.sending.lock().unwrap() }

    // Send all that TLS wants to send. Without a limit the socket must not block.
    fn push(&self, sending: &mut Sending, limit: Option<Duration>) -> io::Result<()> {
        let start = Instant::now();
        loop {
            while sending.at < sending.out.len() {
                if let Some(limit) = limit {
                    let left = limit.saturating_sub(start.elapsed());
                    if left.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
                    self.socket.set_write_timeout(Some(left))?;
                }
                match (&self.socket).write(&sending.out[sending.at..]) {
                    Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                    Ok(count) => sending.at += count,
                    Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                    Err(error) => return Err(error),
                }
            }
            sending.at = 0;
            sending.out.resize(RECORD, 0);
            let count = ffi::take(&mut self.session().tls, &mut sending.out);
            sending.out.truncate(usize::try_from(count).unwrap_or(0));
            if sending.out.is_empty() { return Ok(()); }
        }
    }

    fn at_once<R>(&self, action: impl FnOnce() -> io::Result<R>) -> io::Result<R> {
        if self.blocks { self.socket.set_nonblocking(true)?; }
        let result = action();
        if self.blocks { self.socket.set_nonblocking(false)?; }
        result
    }

    // A close message, or an answer to new keys. It never waits. If a writer is busy, that one
    // sends it, or the next one.
    fn push_soon(&self) {
        let Ok(mut sending) = self.sending.try_lock() else { return; };
        let _ = self.at_once(|| self.push(&mut sending, None));
    }

    fn write(&self, bytes: &[u8], limit: Option<Duration>) -> io::Result<usize> {
        if bytes.is_empty() { return Ok(0); }
        let mut sending = self.sending();
        self.push(&mut sending, limit)?;
        if sending.owed != 0 {
            let count = sending.owed.min(bytes.len());
            sending.owed -= count;
            return Ok(count);
        }
        let taken = {
            let mut session = self.session();
            let taken = ffi::write(&mut session.tls, &bytes[..bytes.len().min(PIECE)]);
            let Ok(taken) = usize::try_from(taken) else { return Err(session.failure()); };
            taken
        };
        match self.push(&mut sending, limit) {
            Ok(()) => Ok(taken),
            Err(error) => {
                if waits(&error) { sending.owed = taken; }
                Err(error)
            }
        }
    }

    fn write_waiting(&self, bytes: &[u8]) -> io::Result<usize> {
        self.write(bytes, Some(Duration::from_nanos(self.write_limit.load(Ordering::Acquire))))
    }

    // Read the socket once.
    fn fetch(&self, room: &mut [u8]) -> io::Result<()> {
        let count = (&self.socket).read(room)?;
        if count == 0 { return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "TLS: the connection was cut without a close message")); }
        let mut session = self.session();
        session.held.extend_from_slice(&room[..count]);
        session.feed()
    }

    // What has arrived on an idle connection. The socket must not block. False if it may not be
    // used again.
    fn still(&self) -> io::Result<bool> {
        // The last request was given up in the middle.
        if self.sending().owed != 0 { return Ok(false); }
        let mut room = [0; 4096];
        let mut seen = 0;
        while seen < MAX_IDLE {
            match (&self.socket).read(&mut room) {
                Ok(0) => return Ok(false),
                Ok(count) => {
                    seen += count;
                    let mut session = self.session();
                    if !session.held.is_empty() { return Ok(false); }
                    if ffi::put(&mut session.tls, &room[..count]) != count as isize { return Ok(false); }
                }
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => {
                    // New keys want an answer.
                    self.push_soon();
                    let mut session = self.session();
                    return Ok(session.held.is_empty() && ffi::quiet(&mut session.tls));
                }
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) => return Err(error),
            }
        }
        Ok(false)
    }

    // RFC 9112 section 9.8. The peer should learn that this is the end and not a cut. If TLS has
    // failed, an alert says why.
    fn goodbye(&self) {
        ffi::close(&mut self.session().tls);
        self.push_soon();
    }
}

/// One TLS connection under a `ClientConnection`. A read of 0 bytes is the end that the peer
/// announced. A cut is an error.
pub struct TlsTransport {
    shared: Arc<Shared>,
    limit: Cell<Duration>,
    // The timeout that the socket has now.
    armed: Cell<Duration>,
    room: Vec<u8>,
}

/// Writes to the same connection while another thread reads.
pub struct TlsWriter(Arc<Shared>);

impl TlsTransport {
    // Read the socket once.
    fn fetch(&mut self, left: Duration) -> io::Result<()> {
        if left.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
        if self.armed.get() != left {
            self.shared.socket.set_read_timeout(Some(left))?;
            self.armed.set(left);
        }
        self.shared.fetch(&mut self.room)
    }
}

impl Read for TlsTransport {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        // A peer that sends only tickets gets no more time than one that sends nothing.
        let (start, limit) = (Instant::now(), self.limit.get());
        let mut left = limit;
        loop {
            let read = self.shared.session().read(dst)?;
            if let Some(count) = read { return Ok(count); }
            self.fetch(left)?;
            // New keys want an answer.
            self.shared.push_soon();
            left = limit.saturating_sub(start.elapsed());
        }
    }
}

impl TimedRead for TlsTransport {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> {
        if timeout.is_zero() { return Err(io::ErrorKind::InvalidInput.into()); }
        self.limit.set(timeout);
        Ok(())
    }
}

impl Write for TlsTransport {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.shared.write_waiting(bytes) }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl Write for TlsWriter {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.write_waiting(bytes) }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl ClientTransport for TlsTransport {
    type Writer = TlsWriter;

    fn configure(&self, timeout: Duration) -> io::Result<()> {
        if timeout.is_zero() { return Err(io::ErrorKind::InvalidInput.into()); }
        self.shared.write_limit.store(nanos(timeout), Ordering::Release);
        Ok(())
    }

    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> {
        match self.shared.at_once(|| self.shared.write(bytes, None)) {
            Err(error) if waits(&error) => Ok(0),
            other => other,
        }
    }

    fn upload_writer(&self) -> io::Result<TlsWriter> { Ok(TlsWriter(self.shared.clone())) }

    fn unread(&self) -> io::Result<bool> {
        Ok(!self.shared.at_once(|| self.shared.still())?)
    }

    fn shutdown_write(&self) -> io::Result<()> {
        self.shared.goodbye();
        self.shared.socket.shutdown(Shutdown::Write)
    }

    fn abort_upload(writer: &TlsWriter) { let _ = writer.0.socket.shutdown(Shutdown::Both); }
}

impl Drop for TlsTransport {
    fn drop(&mut self) { self.shared.goodbye(); }
}

impl ClientLayer for ClientTls {
    fn start(&self, host: &str, socket: TcpStream) -> io::Result<Box<dyn LayeredSocket>> {
        socket.set_nodelay(true)?;
        // A client for one host has its name already, and the connection may go to no other.
        let host = if self.one { "" } else { host };
        Ok(Box::new(TlsSocket(self.begin(host, socket, false)?)))
    }
}

/// One connection of an async pool. Its thread is the only one here, so no lock is ever taken.
struct TlsSocket(Shared);

impl Read for TlsSocket {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let read = self.0.session().read(dst)?;
        if let Some(count) = read { return Ok(count); }
        self.0.fetch(&mut [0; RECORD])?;
        // New keys want an answer.
        self.0.push_soon();
        self.0.session().read(dst)?.ok_or(io::ErrorKind::Interrupted.into())
    }
}

impl Write for TlsSocket {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.write(bytes, None) }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl LayeredSocket for TlsSocket {
    fn shake(&mut self) -> io::Result<LayerState> {
        let mut room = [0; RECORD];
        loop {
            let state = ffi::shaking(&self.0.session().tls);
            match self.0.push(&mut self.0.sending(), None) {
                Err(error) if waits(&error) => return Ok(LayerState::NeedsWrite),
                other => other?,
            }
            match state {
                0 => return Ok(LayerState::Open),
                1 => match self.0.fetch(&mut room) {
                    Err(error) if waits(&error) => return Ok(LayerState::NeedsRead),
                    Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                    other => other?,
                },
                _ => return Err(self.0.session().failure()),
            }
        }
    }

    fn quiet(&mut self) -> io::Result<bool> { self.0.still() }

    fn finish(&mut self) {
        self.0.goodbye();
        let _ = self.0.socket.shutdown(Shutdown::Write);
    }
}

impl Drop for TlsSocket {
    fn drop(&mut self) { self.0.goodbye(); }
}
