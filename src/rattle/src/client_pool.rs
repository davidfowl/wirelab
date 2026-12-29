//! A bounded set of connections to one origin. See spec/CLIENT-POOL.md.
use crate::client_hosts::Hub;
use crate::source::Unsent;
use crate::{shutdown, target, ClientConnection, ClientDownload, ClientOptions, ClientRequest, ClientTrailers, ClientTransport, ClientUpload, Fields, Response, TimedRead};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::cell::Cell;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};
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
    /// Off by default. Send a request a second time, on a new connection, if the
    /// origin ended a connection that had served before without a byte of a reply.
    /// Only for GET, HEAD, OPTIONS, TRACE, PUT and DELETE (RFC 9110 §9.2.2), and
    /// never with an upload. Turn it on only if the origin really treats these
    /// methods as idempotent. Both tries share one time limit.
    pub send_idempotent_again: bool,
    pub client: ClientOptions,
}

impl Default for ClientPoolOptions {
    fn default() -> Self {
        Self {
            max_connections: 8,
            idle_timeout: Duration::from_secs(5),
            max_wait: Duration::from_secs(10),
            send_idempotent_again: false,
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

// RFC 9110 §9.2.2. A second one has the effect of one.
pub(crate) fn idempotent(request: &ClientRequest<'_>) -> bool {
    matches!(request.method, "GET" | "HEAD" | "OPTIONS" | "TRACE" | "PUT" | "DELETE")
}

pub(crate) fn ended(error: &io::Error) -> bool {
    !matches!(error.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock | io::ErrorKind::InvalidData | io::ErrorKind::Other)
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
    // Some byte came back.
    heard: Arc<AtomicBool>,
    // The socket of the client that a proxy asks for, or NOBODY.
    asker: Arc<AtomicI32>,
    limit: Cell<Duration>,
}

const NOBODY: i32 = -1;
// How often a proxy that waits for the origin looks whether its client is still there.
fn look() -> Duration { Duration::from_secs(1) }

impl<T: TimedRead> Read for Watched<T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let count = self.wait(dst)?;
        if count != 0 { self.heard.store(true, Ordering::Release); }
        Ok(count)
    }
}

impl<T: TimedRead> Watched<T> {
    fn wait(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let asker = self.asker.load(Ordering::Acquire);
        if asker == NOBODY { return self.inner.read(dst); }
        let start = Instant::now();
        loop {
            let result = self.inner.read(dst);
            let quiet = matches!(&result, Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut));
            let left = self.limit.get().saturating_sub(start.elapsed());
            if !quiet || left.is_zero() { return result; }
            if shutdown::left(asker) { return Err(io::ErrorKind::Other.into()); }
            self.inner.read_timeout(left.min(look()))?;
        }
    }
}

impl<T: TimedRead> TimedRead for Watched<T> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.limit.set(timeout);
        self.inner.read_timeout(if self.asker.load(Ordering::Acquire) == NOBODY { timeout } else { timeout.min(look()) })
    }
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

pub(crate) struct Pooled<T> {
    client: ClientConnection<Watched<T>>,
    offered: Arc<AtomicBool>,
    heard: Arc<AtomicBool>,
    asker: Arc<AtomicI32>,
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

// A second turn finds the source untouched, because nothing was offered in the first.
fn lend<'a>(upload: &'a mut ClientUpload<'_>) -> ClientUpload<'a> {
    let trailers = match &mut upload.trailers {
        Some(it) => Some(ClientTrailers { names: it.names, read: &mut *it.read }),
        None => None,
    };
    ClientUpload { source: &mut *upload.source, length: upload.length, trailers }
}

/// A reply whose head has arrived and whose content is still on its connection.
/// Copy the content, or drop the reply to give it up, which closes the connection.
/// Until then it keeps its place in the pool. The time limit of the exchange goes on,
/// so a copy that starts too late fails.
pub struct PendingReply<T: ClientTransport = TcpStream> {
    pub status: usize,
    pub headers: Fields,
    length: Option<usize>,
    // Sent beside the content. The connection stays out of the pool until both have ended.
    pub(crate) unsent: Option<Unsent<T::Writer>>,
    lease: Option<Lease<T, Arc<ClientPool<T>>>>,
}

impl<T: ClientTransport> PendingReply<T> {
    /// The length that frames the content, or None if only its end will tell.
    pub fn content_length(&self) -> Option<usize> { self.length }
    /// False for a reply that cannot have content, and for one of length zero.
    pub fn has_content(&self) -> bool { self.lease.is_some() }

    /// Write the content to `sink` as it arrives and return its size. It is complete
    /// only if this returns Ok. A failure can leave a prefix.
    pub fn copy_to(mut self, sink: &mut dyn Write) -> Result<usize, ClientPoolError> { self.copy(sink) }

    /// The rest of the upload has been sent, and the content copied.
    pub(crate) fn sent(mut self) {
        if let Some(held) = self.lease.as_mut().and_then(|lease| lease.held.as_mut()) { held.client.sent(); }
    }

    pub(crate) fn copy(&mut self, sink: &mut dyn Write) -> Result<usize, ClientPoolError> {
        let Some(lease) = &mut self.lease else { return Ok(0); };
        let Some(held) = &mut lease.held else { return Ok(0); };
        let result = held.client.finish(sink);
        let local = held.client.local;
        result.map_err(|error| failed(local, error))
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
    // For ClientHosts, with the number of this pool. Every open connection also has a
    // place there, idle or not.
    hub: Option<(Arc<Hub<T>>, u64)>,
}

// A call borrows the pool. A reply that is still open shares it.
trait Holds<T: ClientTransport> { fn pool(&self) -> &ClientPool<T>; }
impl<T: ClientTransport> Holds<T> for &ClientPool<T> { fn pool(&self) -> &ClientPool<T> { self } }
impl<T: ClientTransport> Holds<T> for Arc<ClientPool<T>> { fn pool(&self) -> &ClientPool<T> { self } }

// One of the pool's connections, or the right to open one. Dropping it is the
// only way back, so an error or a panic in `connect` cannot lose the place.
struct Lease<T: ClientTransport, P: Holds<T>> {
    pool: P,
    held: Option<Pooled<T>>,
    // Whether it has a place in the hub as well.
    counted: bool,
}

impl<T: ClientTransport, P: Holds<T>> Drop for Lease<T, P> {
    fn drop(&mut self) {
        let pool = self.pool.pool();
        let mut state = pool.expire(pool.state.lock().unwrap());
        if let Some(mut held) = self.held.take() {
            held.asker.store(NOBODY, Ordering::Release);
            // The client does not look for unread bytes before its first request.
            let mut good = held.answered && held.client.can_send() && !state.closed;
            if good && let Some((hub, id)) = &pool.hub && hub.wanted() {
                // A request for another host may have waited longer than any of ours.
                drop(state);
                match hub.offer(*id, held) {
                    None => { pool.freed(false); return; }
                    Some(back) => held = back,
                }
                good = false;
                state = pool.state.lock().unwrap();
            }
            if good {
                state.idle.push((held, Instant::now()));
                let next = state.next(pool.options.max_connections);
                drop(state);
                if let Some(turn) = next { turn.notify_all(); }
                // Someone may have begun to wait just now, before it could see this one.
                if let Some((hub, _)) = &pool.hub && hub.wanted() { hub.evict(); }
                return;
            }
            // Close before the place is free, or the peer could see one too many.
            drop(state);
            drop(held);
        } else { drop(state); }
        pool.freed(self.counted);
    }
}

impl<T: ClientTransport> ClientPool<T> {
    /// `connect` opens a transport to the peer that serves `authority`. It must
    /// bound its own wait. The pool sets no limit, and closing waits for it.
    /// An idle connection whose transport keeps the default `unread` is reused
    /// without a look at what the peer did. Nothing is opened until a request needs it.
    pub fn new(authority: &str, options: ClientPoolOptions,
               connect: impl Fn() -> io::Result<T> + Send + Sync + 'static) -> io::Result<Self> {
        Self::within(authority, options, Box::new(connect), None)
    }

    pub(crate) fn within(authority: &str, options: ClientPoolOptions, connect: Box<dyn Fn() -> io::Result<T> + Send + Sync>,
                         hub: Option<(Arc<Hub<T>>, u64)>) -> io::Result<Self> {
        if options.max_connections == 0 || target::authority(authority, false).is_none() {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let state = State { idle: Vec::new(), open: 0, waiting: Vec::new(), tickets: 0, closed: false };
        Ok(Self { authority: authority.to_owned(), options, connect,
                  state: Mutex::new(state), drained: Condvar::new(), hub })
    }

    /// Send on the connection used last, or open one, or wait for one. A request
    /// moves to another connection only if none of its bytes were offered.
    pub fn send(&self, request: &ClientRequest<'_>) -> Result<Response, ClientPoolError> {
        self.exchange(idempotent(request), |client| client.send(request))
    }

    /// Stream the content of the reply into `sink`, as `ClientConnection::download` does.
    /// The connection stays in use until all of it was written, so a slow sink keeps its place.
    pub fn download(&self, request: &ClientRequest<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.exchange(idempotent(request), |client| client.download(request, sink))
    }

    /// Stream an upload and the reply, as `ClientConnection::upload` does. The
    /// source is read once, and only after the request has a connection.
    pub fn upload(&self, request: &ClientRequest<'_>, mut upload: ClientUpload<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.exchange(false, |client| client.upload(request, lend(&mut upload), sink))
    }

    /// Send a request and return at the head of its final reply. See `PendingReply`.
    /// An upload has ended by then, or was stopped because the reply is an error.
    pub fn open(self: &Arc<Self>, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>) -> Result<PendingReply<T>, ClientPoolError> {
        self.open_with(request, upload, &|| {}, NOBODY, false)
    }

    // `wake` runs when the upload is stopped or paused, for a source that waits for its own peer.
    // With `partial`, a reply with content comes at once, and `unsent` holds the rest of the upload.
    // The exchange ends if the socket `asker` is given up. It must stay open until then.
    pub(crate) fn open_with(self: &Arc<Self>, request: &ClientRequest<'_>, mut upload: Option<ClientUpload<'_>>,
                            wake: &dyn Fn(), asker: i32, partial: bool) -> Result<PendingReply<T>, ClientPoolError> {
        let repeat = upload.is_none() && idempotent(request);
        let ((reply, unsent), lease) = Self::carry(self.clone(), asker, repeat, |client| client.open(request, upload.as_mut().map(lend), wake, partial))?;
        let left = lease.held.as_ref().and_then(|held| held.client.left());
        // Without content the exchange is over, and the place is free again.
        Ok(PendingReply { status: reply.status, headers: reply.headers, length: left.unwrap_or(Some(0)), unsent,
                          lease: left.map(|_| lease) })
    }

    fn exchange<R>(&self, repeat: bool, run: impl FnMut(&mut ClientConnection<Watched<T>>) -> io::Result<R>) -> Result<R, ClientPoolError> {
        Self::carry(self, NOBODY, repeat, run).map(|(result, _)| result)
    }

    fn carry<R, P: Holds<T>>(pool: P, asker: i32, repeat: bool, mut run: impl FnMut(&mut ClientConnection<Watched<T>>) -> io::Result<R>)
        -> Result<(R, Lease<T, P>), ClientPoolError> {
        let start = Instant::now();
        let held = pool.pool().admit()?;
        let mut lease = Lease { pool, counted: held.is_some(), held };
        if !lease.counted {
            let pool = lease.pool.pool();
            let got = match &pool.hub {
                Some((hub, id)) => hub.take(*id, pool.options.max_wait.saturating_sub(start.elapsed()))?,
                None => None,
            };
            lease.held = got;
            lease.counted = true;
        }
        // The client may have given up while its request waited for the place.
        if asker != NOBODY && start.elapsed() >= look() && shutdown::left(asker) {
            return Err(failed(true, io::ErrorKind::Other.into()));
        }
        let repeat = repeat && lease.pool.pool().options.send_idempotent_again;
        // When the first try began, if this is the second.
        let mut first: Option<Instant> = None;
        loop {
            let fresh = lease.held.is_none();
            if fresh {
                // The first try may have reached the origin.
                let error = |error| if first.is_some() { ClientPoolError::Failed { fault: ClientFault::Ended, error } } else { ClientPoolError::Unopened(error) };
                lease.held = Some(lease.pool.pool().connected().map_err(error)?);
            }
            let held = lease.held.as_mut().unwrap();
            let options = held.client.options;
            if let Some(first) = first {
                let left = |limit: Duration| limit.saturating_sub(first.elapsed());
                let (read, write) = (left(options.read_timeout), left(options.write_timeout));
                if read.is_zero() || write.is_zero() { return Err(failed(false, io::ErrorKind::TimedOut.into())); }
                held.client.options.read_timeout = read;
                held.client.options.write_timeout = write;
            }
            let start = Instant::now();
            held.offered.store(false, Ordering::Release);
            held.heard.store(false, Ordering::Release);
            held.asker.store(asker, Ordering::Release);
            let result = run(&mut held.client);
            // RFC 9112 §9.3.1 and RFC 9110 §9.2.2. The origin may close an idle connection
            // just as a request arrives. On one that never served, or after any byte, it is
            // something else.
            if let Err(error) = &result {
                if repeat && first.is_none() && !fresh && held.answered && !held.client.local && ended(error)
                    && held.offered.load(Ordering::Acquire) && !held.heard.load(Ordering::Acquire) {
                    first = Some(start);
                    lease.held = None;
                    continue;
                }
            }
            held.client.options = options;
            held.answered |= result.is_ok();
            // A request the client refuses leaves the connection usable, and
            // would be refused on any other. Only an idle connection is replaced,
            // and always by a new one, so there are two turns at most.
            let offered = held.offered.load(Ordering::Acquire);
            if fresh || result.is_ok() || held.client.can_send() || offered {
                let (local, open) = (held.client.local, held.client.can_send());
                return match result {
                    Ok(result) => Ok((result, lease)),
                    Err(error) if offered => Err(failed(local, error)),
                    Err(_) if open => Err(ClientPoolError::Refused),
                    Err(error) => Err(ClientPoolError::Unopened(error)),
                };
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
        for held in idle {
            drop(held);
            self.freed(true);
        }
    }

    // After a connection has closed, or without one.
    fn freed(&self, counted: bool) {
        if counted && let Some((hub, _)) = &self.hub { hub.give(); }
        self.release(&mut self.state.lock().unwrap(), 1);
        if let Some((hub, id)) = &self.hub { hub.emptied(*id); }
    }

    // When the connection that was used least recently became idle.
    pub(crate) fn oldest(&self) -> Option<Instant> { self.state.lock().unwrap().idle.first().map(|(_, since)| *since) }

    pub(crate) fn empty(&self) -> bool { self.state.lock().unwrap().open == 0 }

    pub(crate) fn evict(&self) {
        let mut state = self.state.lock().unwrap();
        if state.idle.is_empty() { return; }
        let old = state.idle.remove(0);
        drop(state);
        drop(old);
        self.freed(true);
    }

    pub(crate) fn sweep(&self) { drop(self.expire(self.state.lock().unwrap())); }

    /// Wait until the pool is closed and no connection is left. Each request
    /// still running is bounded by its own timeouts.
    pub fn wait_closed(&self) {
        let state = self.state.lock().unwrap();
        let _state = self.drained.wait_while(state, |s| !s.closed || s.open != 0).unwrap();
    }

    fn connected(&self) -> io::Result<Pooled<T>> {
        let offered = Arc::new(AtomicBool::new(false));
        let asker = Arc::new(AtomicI32::new(NOBODY));
        let heard = Arc::new(AtomicBool::new(false));
        let transport = Watched { inner: (self.connect)()?, offered: offered.clone(), heard: heard.clone(), asker: asker.clone(), limit: Cell::new(Duration::ZERO) };
        let client = ClientConnection::new(transport, &self.authority, self.options.client)?;
        Ok(Pooled { client, offered, heard, asker, answered: false })
    }

    fn admit(&self) -> Result<Option<Pooled<T>>, ClientPoolError> {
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
        result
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
        if let Some((hub, _)) = &self.hub { for _ in 0..count { hub.give(); } }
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
