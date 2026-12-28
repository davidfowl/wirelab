//! A bounded set of connections to one origin. See spec/CLIENT-POOL.md.
use crate::{target, ClientConnection, ClientDownload, ClientOptions, ClientRequest, ClientTrailers, ClientTransport, ClientUpload, Response, TimedRead};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::time::{Duration, Instant};

#[derive(Clone, Copy)]
pub struct ClientPoolOptions {
    /// Open connections, counting those being opened or closed.
    pub max_connections: usize,
    /// Do not reuse a connection that has been idle this long. The pool has no
    /// timer. The next call that takes or returns a connection closes the old ones.
    pub idle_timeout: Duration,
    /// How long a request waits for a connection at the maximum. Zero never waits.
    pub max_wait: Duration,
    pub client: ClientOptions,
}

impl Default for ClientPoolOptions {
    fn default() -> Self {
        Self {
            max_connections: 8,
            idle_timeout: Duration::from_secs(5),
            max_wait: Duration::from_secs(10),
            client: ClientOptions::default(),
        }
    }
}

#[derive(Debug)]
pub enum ClientPoolError {
    /// No connection became free in time. Nothing was sent.
    Full,
    /// The pool was closed before the request had a connection. Nothing was sent.
    Closed,
    /// The client does not send such a request. Another try ends the same way.
    Refused,
    /// No connection could be opened. Nothing was sent.
    Unopened(io::Error),
    /// The peer may have acted on the request. The pool does not send it again.
    Failed { fault: ClientFault, error: io::Error },
}

impl ClientPoolError {
    /// False only if no byte of the request was offered to a connection, so that
    /// another try cannot repeat it. See spec/CLIENT-POOL.md.
    pub fn may_have_been_sent(&self) -> bool { matches!(self, Self::Failed { .. }) }
}

/// What ended an exchange whose request may have been sent.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ClientFault {
    /// A time limit passed.
    TimedOut,
    /// The peer ended or reset the connection before its reply was complete.
    Ended,
    /// The reply breaks the protocol or exceeds a limit of this client.
    BadReply,
    /// Something on this side failed, such as the source or the sink of the caller.
    Local,
}

pub(crate) fn failed(local: bool, error: io::Error) -> ClientPoolError {
    let fault = match error.kind() {
        _ if local => ClientFault::Local,
        io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock => ClientFault::TimedOut,
        io::ErrorKind::InvalidData => ClientFault::BadReply,
        io::ErrorKind::Other => ClientFault::Local,
        _ => ClientFault::Ended,
    };
    ClientPoolError::Failed { fault, error }
}

// Only the transport can say whether a byte was offered to it. An error kind
// cannot: a check of an idle socket and a later write can fail alike.
struct Watched<T> {
    inner: T,
    offered: Arc<AtomicBool>,
}

impl<T: Read> Read for Watched<T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.inner.read(dst) }
}

impl<T: TimedRead> TimedRead for Watched<T> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { self.inner.read_timeout(timeout) }
}

impl<T: Write> Write for Watched<T> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.offered.store(true, Ordering::Release);
        self.inner.write(bytes)
    }
    fn flush(&mut self) -> io::Result<()> { self.inner.flush() }
}

impl<T: ClientTransport> ClientTransport for Watched<T> {
    type Writer = T::Writer;
    fn configure(&self, timeout: Duration) -> io::Result<()> { self.inner.configure(timeout) }
    fn write_wait(&self, timeout: Duration) -> io::Result<()> { self.inner.write_wait(timeout) }
    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.offered.store(true, Ordering::Release);
        self.inner.try_upload(bytes)
    }
    fn upload_writer(&self) -> io::Result<T::Writer> {
        self.offered.store(true, Ordering::Release);
        self.inner.upload_writer()
    }
    fn unread(&self) -> io::Result<bool> { self.inner.unread() }
    fn shutdown_write(&self) -> io::Result<()> { self.inner.shutdown_write() }
    fn abort_upload(writer: &T::Writer) { T::abort_upload(writer); }
}

struct Pooled<T> {
    client: ClientConnection<Watched<T>>,
    offered: Arc<AtomicBool>,
    answered: bool,
}

struct State<T> {
    // Oldest first. Every idle connection is counted in `open`.
    idle: Vec<(Pooled<T>, Instant)>,
    open: usize,
    // First come, first served. Each request sleeps on its own condition.
    waiting: Vec<(u64, Arc<Condvar>)>,
    tickets: u64,
    closed: bool,
}

impl<T> State<T> {
    // Whoever is woken first passes it on if there is more to take. Notify it
    // after the lock is free, or it wakes only to sleep again on the lock.
    fn next(&self, limit: usize) -> Option<Arc<Condvar>> {
        if self.open >= limit && self.idle.is_empty() { return None; }
        self.waiting.first().map(|(_, turn)| turn.clone())
    }
}

/// Share one pool between threads by reference or `Arc`. No lock is held while
/// it opens, uses or closes a connection.
pub struct ClientPool<T = TcpStream> {
    authority: String,
    options: ClientPoolOptions,
    connect: Box<dyn Fn() -> io::Result<T> + Send + Sync>,
    state: Mutex<State<T>>,
    drained: Condvar,
}

// One of the pool's connections, or the right to open one. Dropping it is the
// only way back, so an error or a panic in `connect` cannot lose the place.
struct Lease<'a, T: ClientTransport> {
    pool: &'a ClientPool<T>,
    held: Option<Pooled<T>>,
}

impl<T: ClientTransport> Drop for Lease<'_, T> {
    fn drop(&mut self) {
        let pool = self.pool;
        let mut state = pool.expire(pool.state.lock().unwrap());
        if let Some(held) = self.held.take() {
            // The client does not look for unread bytes before its first request.
            if held.answered && held.client.can_send() && !state.closed {
                state.idle.push((held, Instant::now()));
                let next = state.next(pool.options.max_connections);
                drop(state);
                if let Some(turn) = next { turn.notify_all(); }
                return;
            }
            // Close before the place is free, or the peer could see one too many.
            drop(state);
            drop(held);
            state = pool.state.lock().unwrap();
        }
        pool.release(&mut state, 1);
    }
}

impl<T: ClientTransport> ClientPool<T> {
    /// `connect` opens a transport to the peer that serves `authority`. It must
    /// bound its own wait. The pool sets no limit, and closing waits for it.
    /// An idle connection whose transport keeps the default `unread` is reused
    /// without a look at what the peer did. Nothing is opened until a request needs it.
    pub fn new(authority: &str, options: ClientPoolOptions,
               connect: impl Fn() -> io::Result<T> + Send + Sync + 'static) -> io::Result<Self> {
        if options.max_connections == 0 || target::authority(authority, false).is_none() {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let state = State { idle: Vec::new(), open: 0, waiting: Vec::new(), tickets: 0, closed: false };
        Ok(Self { authority: authority.to_owned(), options, connect: Box::new(connect),
                  state: Mutex::new(state), drained: Condvar::new() })
    }

    /// Send on the connection used last, or open one, or wait for one. A request
    /// moves to another connection only if none of its bytes were offered.
    pub fn send(&self, request: &ClientRequest<'_>) -> Result<Response, ClientPoolError> {
        self.exchange(|client| client.send(request))
    }

    /// Stream the content of the reply into `sink`, as `ClientConnection::download` does.
    /// The connection stays in use until all of it was written, so a slow sink keeps its place.
    pub fn download(&self, request: &ClientRequest<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.exchange(|client| client.download(request, sink))
    }

    /// Stream an upload and the reply, as `ClientConnection::upload` does. The
    /// source is read once, and only after the request has a connection.
    pub fn upload(&self, request: &ClientRequest<'_>, mut upload: ClientUpload<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.exchange(|client| {
            // A second turn finds the source untouched, because nothing was offered in the first.
            let trailers = match &mut upload.trailers {
                Some(it) => Some(ClientTrailers { names: it.names, read: &mut *it.read }),
                None => None,
            };
            client.upload(request, ClientUpload { source: &mut *upload.source, length: upload.length, trailers }, sink)
        })
    }

    fn exchange<R>(&self, mut run: impl FnMut(&mut ClientConnection<Watched<T>>) -> io::Result<R>) -> Result<R, ClientPoolError> {
        let mut lease = self.admit()?;
        loop {
            let fresh = lease.held.is_none();
            if fresh { lease.held = Some(self.open().map_err(ClientPoolError::Unopened)?); }
            let held = lease.held.as_mut().unwrap();
            held.offered.store(false, Ordering::Release);
            let result = run(&mut held.client);
            held.answered |= result.is_ok();
            // A request the client refuses leaves the connection usable, and
            // would be refused on any other. Only an idle connection is replaced,
            // and always by a new one, so there are two turns at most.
            let offered = held.offered.load(Ordering::Acquire);
            if fresh || result.is_ok() || held.client.can_send() || offered {
                let (local, open) = (held.client.local, held.client.can_send());
                return result.map_err(|error| match offered {
                    true => failed(local, error),
                    false if open => ClientPoolError::Refused,
                    false => ClientPoolError::Unopened(error),
                });
            }
            // It closes here. The lease keeps the place.
            lease.held = None;
        }
    }

    /// Refuse new and waiting requests and close every idle connection. Requests
    /// that have a place run to their end. This does not wait for them.
    pub fn close(&self) {
        let mut state = self.state.lock().unwrap();
        state.closed = true;
        for (_, turn) in &state.waiting { turn.notify_all(); }
        let idle = std::mem::take(&mut state.idle);
        drop(state);
        let count = idle.len();
        drop(idle);
        self.release(&mut self.state.lock().unwrap(), count);
    }

    /// Wait until the pool is closed and no connection is left. Each request
    /// still running is bounded by its own timeouts.
    pub fn wait_closed(&self) {
        let state = self.state.lock().unwrap();
        let _state = self.drained.wait_while(state, |s| !s.closed || s.open != 0).unwrap();
    }

    fn open(&self) -> io::Result<Pooled<T>> {
        let offered = Arc::new(AtomicBool::new(false));
        let transport = Watched { inner: (self.connect)()?, offered: offered.clone() };
        let client = ClientConnection::new(transport, &self.authority, self.options.client)?;
        Ok(Pooled { client, offered, answered: false })
    }

    fn admit(&self) -> Result<Lease<'_, T>, ClientPoolError> {
        let start = Instant::now();
        let limit = self.options.max_connections;
        let mut ticket = None;
        let mut state = self.state.lock().unwrap();
        let result = loop {
            state = self.expire(state);
            if state.closed { break Err(ClientPoolError::Closed); }
            let first = state.waiting.first().map(|(id, _)| *id);
            if first == ticket {
                if let Some((held, _)) = state.idle.pop() { break Ok(Some(held)); }
                if state.open < limit {
                    state.open += 1;
                    break Ok(None);
                }
            }
            // Look before giving up. The wait can end by both at once.
            let left = self.options.max_wait.saturating_sub(start.elapsed());
            if left.is_zero() { break Err(ClientPoolError::Full); }
            if ticket.is_none() {
                state.tickets += 1;
                ticket = Some(state.tickets);
                let entry = (state.tickets, Arc::new(Condvar::new()));
                state.waiting.push(entry);
            }
            let turn = state.waiting.iter().find(|(id, _)| Some(*id) == ticket).unwrap().1.clone();
            state = turn.wait_timeout(state, left).unwrap().0;
        };
        if ticket.is_some() { state.waiting.retain(|(id, _)| Some(*id) != ticket); }
        let next = state.next(limit);
        drop(state);
        if let Some(turn) = next { turn.notify_all(); }
        result.map(|held| Lease { pool: self, held })
    }

    // The lock is free while the old connections close, so the state can have
    // changed on return. Their places count as taken until they are gone.
    fn expire<'a>(&'a self, mut state: MutexGuard<'a, State<T>>) -> MutexGuard<'a, State<T>> {
        let mut old = Vec::new();
        while state.idle.first().is_some_and(|(_, since)| since.elapsed() >= self.options.idle_timeout) {
            old.push(state.idle.remove(0));
        }
        if old.is_empty() { return state; }
        drop(state);
        let count = old.len();
        drop(old);
        state = self.state.lock().unwrap();
        self.release(&mut state, count);
        state
    }

    fn release(&self, state: &mut State<T>, count: usize) {
        state.open -= count;
        if let Some(turn) = state.next(self.options.max_connections) { turn.notify_all(); }
        if state.closed && state.open == 0 { self.drained.notify_all(); }
    }
}
