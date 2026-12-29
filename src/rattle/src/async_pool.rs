//! The client pool for callers that must not block. See spec/CLIENT-POOL.md.
//!
//! One thread owns every socket and every deadline. A request that waits, for
//! a connection or for its reply, is an entry in a table and holds no thread.
//! The same thread can serve many hosts. See spec/CLIENT-HOSTS.md.
use crate::connect::{ClientConnect, Opening};
use crate::client_pool::{ended, failed, idempotent, ClientFault, ClientPoolError, ClientPoolOptions};
use crate::connection::{self, ClientRequest};
use crate::message::{self, Chunks, Head};
#[cfg(not(feature = "contracts"))]
use crate::outbound;
use crate::policy::Mode;
use crate::client_layer::{ClientLayer, LayerState, LayeredSocket, Wire};
use crate::shutdown::os_error;
use crate::{client_hosts, line_table, ClientUpload, Fields};
use std::collections::{HashMap, VecDeque};
use std::fs::File;
use std::future::Future;
use std::io::{self, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex};
use std::task::{Context, Poll, Waker};
use std::time::{Duration, Instant};

#[cfg(feature = "contracts")]
use std::os::linux;
#[cfg(not(feature = "contracts"))]
use crate::shutdown::linux;

// Linux x86-64.
pub(crate) const CLOEXEC: u32 = 0o2_000_000;
pub(crate) const NONBLOCK: u32 = 0o4_000;
const EPOLL_CTL_ADD: u32 = 1;
pub(crate) const EPOLLIN: u32 = 1;
pub(crate) const EPOLLOUT: u32 = 4;
const EPOLLERR: u32 = 8;
const EPOLLHUP: u32 = 0x10;
const EPOLLRDHUP: u32 = 0x2000;
const EPOLLET: u32 = 1 << 31;
const EINPROGRESS: i32 = 115;

const BELL: u64 = u64::MAX;
const EVENTS: usize = 64;
const SCRATCH: usize = 64 * 1024;
// Reads from one connection before the others get their turn.
const TURNS: usize = 8;
// Parts of one upload before the others get their turn, and the size of one.
const PARTS: usize = 64;
const PART: usize = 8192;

// ---- What a caller holds ----

/// Connections to one address, shared by many requests. Dropping the pool
/// closes it. Requests that have a place still finish.
pub struct AsyncClientPool {
    front: Front,
    authority: String,
}

/// One client for many hosts. Its only thread keeps the
/// connections to all of them. A host without a connection or a request takes
/// no memory. Dropping the client closes it, as with `AsyncClientPool`.
pub struct AsyncClientHosts {
    front: Front,
}

struct Front {
    shared: Arc<Shared>,
    // The port of an authority that names none.
    usual: u16,
    max_body: usize,
    again: bool,
}

type Connector = dyn Fn(&str, u16) -> io::Result<ClientConnect> + Send;

/// A request on its way. It has started, whether or not anybody polls it.
/// Dropping it early gives up its turn, or closes its connection.
pub struct ClientExchange {
    ticket: Arc<Ticket>,
    shared: Option<Arc<Shared>>,
}

/// Where a request gets its content, and where that of its reply goes. The
/// pool's only thread calls both, so they must not block or panic. When one has
/// nothing to do yet it returns `WouldBlock`, and is asked again after
/// `ClientResume::resume`. Any other error ends the exchange and closes its
/// connection. The waiting counts against the timeouts.
#[derive(Default)]
pub struct ClientStreams {
    /// Read once, from the moment the request has a connection.
    pub source: Option<Box<dyn Read + Send>>,
    /// The size of the upload. Without one it ends with the source.
    pub length: Option<usize>,
    /// Takes the content instead of `ClientReply::body`. A failure can leave a
    /// prefix, so publish it only after the exchange returned its reply.
    pub sink: Option<Box<dyn Write + Send>>,
}

/// Lets a waiting source or sink go on, from any thread. One call too many does
/// no harm.
#[derive(Clone)]
pub struct ClientResume {
    ticket: Arc<Ticket>,
    shared: Option<Arc<Shared>>,
}

impl ClientResume {
    pub fn resume(&self) {
        let Some(shared) = &self.shared else { return; };
        self.ticket.resumed.store(true, Ordering::Release);
        shared.tell(|inbox| inbox.resumed = true);
    }
}

/// A complete reply. Unlike a Response it can hold no server callbacks, so
/// the native checker can prove that a task that awaits it may change threads.
pub struct ClientReply {
    pub status: usize,
    pub headers: Fields,
    pub body: Vec<u8>,
    pub trailers: Fields,
}

struct Shared {
    inbox: Mutex<Inbox>,
    bell: File,
    ended: Condvar,
    hosts: AtomicUsize,
}

struct Inbox {
    jobs: Vec<Job>,
    // Some exchange was dropped before its end.
    gone: bool,
    // Some source or sink can go on.
    resumed: bool,
    closing: bool,
    // The loop is about to sleep, or sleeps, and needs the bell.
    asleep: bool,
    ended: bool,
}

struct Ticket {
    gone: AtomicBool,
    resumed: AtomicBool,
    cell: Mutex<Cell>,
}

struct Cell {
    result: Option<Result<ClientReply, ClientPoolError>>,
    waker: Option<Waker>,
}

// Dropping a job answers its caller, whatever happened to the loop.
struct Job {
    ticket: Arc<Ticket>,
    // Which origin it is for. Until the loop has looked, `host` says it.
    origin: usize,
    host: Option<(String, u16)>,
    bytes: Vec<u8>,
    head: usize,
    close: bool,
    since: Instant,
    // It has a connection, so the peer may have it.
    begun: bool,
    // It may be sent a second time.
    repeat: bool,
    // The end of the first try's time, if this is the second.
    until: Option<Instant>,
    streams: Option<Box<Streams>>,
}

struct Streams {
    source: Option<Box<dyn Read + Send>>,
    sink: Option<Box<dyn Write + Send>>,
    chunked: bool,
    left: usize,
    overhead: usize,
    // The limit is above 16 MiB, so there may be any number of chunks.
    endless: bool,
    // What was read last, framed, and how much of it is out.
    part: Vec<u8>,
    sent: usize,
}

impl Streams {
    fn writing(&self) -> bool { self.source.is_some() || self.sent < self.part.len() }

    // Read and frame the next part, as ClientUpload::send does.
    fn fill(&mut self) -> io::Result<()> {
        const PREFIX: usize = 4 + 2;
        let Some(source) = self.source.as_mut() else { return Ok(()); };
        let window = outbound::source_window(self.chunked, self.left, PART);
        let mut bytes = [0u8; PREFIX + PART + 2];
        let n = loop {
            match source.read(&mut bytes[PREFIX..PREFIX + window]) {
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                other => break other?,
            }
        };
        if n > window || n > self.left { return Err(io::ErrorKind::InvalidData.into()); }
        self.part.clear();
        self.sent = 0;
        if n == 0 {
            // RFC 9112 §§6.3, 7.1 and 8. Never terminate a failed upload.
            if !self.chunked { return Err(io::ErrorKind::UnexpectedEof.into()); }
            self.part.extend_from_slice(b"0\r\n\r\n");
            self.source = None;
            return Ok(());
        }
        let (mut start, mut end) = (PREFIX, PREFIX + n);
        if self.chunked {
            start = PREFIX - 2;
            let mut size = n;
            while size > 0 {
                start -= 1;
                bytes[start] = b"0123456789abcdef"[size % 16];
                size /= 16;
            }
            self.overhead = self.overhead.checked_sub(PREFIX - start + 2).ok_or(io::ErrorKind::InvalidData)?;
            if self.endless { self.overhead = message::earn(self.overhead, n); }
            bytes[PREFIX - 2..PREFIX].copy_from_slice(b"\r\n");
            bytes[end..end + 2].copy_from_slice(b"\r\n");
            end += 2;
        }
        self.part.extend_from_slice(&bytes[start..end]);
        self.left -= n;
        if !self.chunked && self.left == 0 { self.source = None; }
        Ok(())
    }
}

impl Ticket {
    fn new(result: Option<Result<ClientReply, ClientPoolError>>) -> Self {
        Self { gone: AtomicBool::new(false), resumed: AtomicBool::new(false), cell: Mutex::new(Cell { result, waker: None }) }
    }

    fn finish(&self, result: Result<ClientReply, ClientPoolError>) -> Option<Waker> {
        let mut cell = self.cell.lock().unwrap();
        cell.result = Some(result);
        cell.waker.take()
    }
}

impl Drop for Job {
    fn drop(&mut self) {
        // One reference is ours. The caller's is gone if it stopped waiting.
        let unanswered = {
            let mut cell = self.ticket.cell.lock().unwrap();
            let lost = if self.begun { failed(true, io::ErrorKind::Other.into()) } else { ClientPoolError::Closed };
            if cell.result.is_none() { cell.result = Some(Err(lost)); cell.waker.take() } else { None }
        };
        if let Some(waker) = unanswered { waker.wake(); }
    }
}

impl Shared {
    // Tell the loop about news. The bell costs a system call, so only a
    // sleeping loop gets it.
    fn tell(&self, change: impl FnOnce(&mut Inbox)) {
        let mut inbox = self.inbox.lock().unwrap();
        change(&mut inbox);
        let asleep = std::mem::replace(&mut inbox.asleep, false);
        drop(inbox);
        if asleep { let _ = (&self.bell).write(&1u64.to_le_bytes()); }
    }
}

impl AsyncClientPool {
    /// Every connection goes to `address`. Opening one ends after `connect_timeout`.
    /// This starts the pool's only thread.
    pub fn new(authority: &str, address: SocketAddr, connect_timeout: Duration,
               options: ClientPoolOptions) -> io::Result<Self> {
        if connect_timeout.is_zero() { return Err(io::ErrorKind::InvalidInput.into()); }
        Self::connecting(authority, ClientConnect::fixed(address, connect_timeout), options)
    }

    /// The same for a host name, which each new connection looks up again. A
    /// lookup runs on a thread of its own, and there is never more than one.
    pub fn connecting(authority: &str, target: ClientConnect, options: ClientPoolOptions) -> io::Result<Self> {
        Self::start(authority, target, options, None)
    }

    /// The same with a layer such as TLS on every connection. The limit of `target` covers the
    /// layer's start too.
    pub fn layered(authority: &str, target: ClientConnect, layer: Box<dyn ClientLayer>, options: ClientPoolOptions) -> io::Result<Self> {
        Self::start(authority, target, options, Some(layer))
    }

    fn start(authority: &str, target: ClientConnect, options: ClientPoolOptions, layer: Option<Box<dyn ClientLayer>>) -> io::Result<Self> {
        if !connection::valid(authority, &options.client) { return Err(io::ErrorKind::InvalidInput.into()); }
        let Some((host, _)) = client_hosts::split(authority, 80) else { return Err(io::ErrorKind::InvalidInput.into()); };
        let only = Origin { name: None, host: bare(&host).to_owned(), target, places: 0, waiting: VecDeque::new() };
        Ok(Self { front: Front::start(options.max_connections, options, Some(only), None, layer, 80)?, authority: authority.to_owned() })
    }

    /// Start a request and return at once. The body is copied. A request the
    /// client refuses fails here and never takes a connection. That includes
    /// `expect_continue` and `interim`, which this pool does not offer.
    pub fn send(&self, request: &ClientRequest<'_>) -> ClientExchange { self.stream(request, ClientStreams::default()) }

    /// The same for a request that streams its content, its reply or both.
    /// Trailers for the upload are not offered here.
    pub fn stream(&self, request: &ClientRequest<'_>, streams: ClientStreams) -> ClientExchange {
        self.front.stream(&self.authority, None, request, streams)
    }

    /// Refuse new and waiting requests and close every idle connection. This
    /// does not wait for the requests that have a place.
    pub fn close(&self) { self.front.close(); }

    /// Block until the pool is closed and no connection is left.
    pub fn wait_closed(&self) { self.front.wait_closed(); }
}

impl Drop for AsyncClientPool {
    fn drop(&mut self) { self.close(); }
}

impl AsyncClientHosts {
    /// At most `most` connections to all hosts, which may not be less than what
    /// `options` allows for one. Its wait covers both limits. `connector` gets a
    /// host in lower case, without the brackets of an IPv6 address, and the port.
    /// The client's only thread calls it once for each host that comes into use,
    /// so it must not wait:
    ///
    /// `|host, port| ClientConnect::new(host, port, choices())`
    ///
    /// A server that takes host names from outside wants `public_address` in those choices.
    ///
    /// Each lookup has a thread. One that hangs keeps it after its requests gave
    /// up. There are never more than two for each connection in `most`. After
    /// that a request that needs a lookup fails with `Unopened`.
    pub fn new(most: usize, options: ClientPoolOptions,
               connector: impl Fn(&str, u16) -> io::Result<ClientConnect> + Send + 'static) -> io::Result<Self> {
        Self::start(most, options, 80, None, Box::new(connector))
    }

    /// The same with a layer such as TLS on every connection. `usual` is the port of an
    /// authority that names none, so 443 for HTTPS.
    pub fn layered(most: usize, options: ClientPoolOptions, usual: u16, layer: Box<dyn ClientLayer>,
                   connector: impl Fn(&str, u16) -> io::Result<ClientConnect> + Send + 'static) -> io::Result<Self> {
        Self::start(most, options, usual, Some(layer), Box::new(connector))
    }

    fn start(most: usize, options: ClientPoolOptions, usual: u16, layer: Option<Box<dyn ClientLayer>>, connector: Box<Connector>) -> io::Result<Self> {
        if most < options.max_connections { return Err(io::ErrorKind::InvalidInput.into()); }
        Ok(Self { front: Front::start(most, options, None, Some(connector), layer, usual)? })
    }

    /// Start a request to a host[:port] and return at once, as `AsyncClientPool::send` does.
    pub fn send(&self, authority: &str, request: &ClientRequest<'_>) -> ClientExchange { self.stream(authority, request, ClientStreams::default()) }

    /// The same for a request that streams its content, its reply or both.
    pub fn stream(&self, authority: &str, request: &ClientRequest<'_>, streams: ClientStreams) -> ClientExchange {
        let Some((host, port)) = client_hosts::split(authority, self.front.usual) else { return ClientExchange::refused(); };
        self.front.stream(&client_hosts::spell(&host, port, self.front.usual), Some((host, port)), request, streams)
    }

    /// Hosts with a connection or a request right now.
    pub fn count(&self) -> usize { self.front.shared.hosts.load(Ordering::Acquire) }

    /// Refuse new and waiting requests and close every idle connection. This
    /// does not wait for the requests that have a place.
    pub fn close(&self) { self.front.close(); }

    /// Block until the client is closed and no connection is left.
    pub fn wait_closed(&self) { self.front.wait_closed(); }
}

impl Drop for AsyncClientHosts {
    fn drop(&mut self) { self.close(); }
}

impl Front {
    fn start(most: usize, options: ClientPoolOptions, only: Option<Origin>, connector: Option<Box<Connector>>,
             layer: Option<Box<dyn ClientLayer>>, usual: u16) -> io::Result<Self> {
        if options.max_connections == 0 { return Err(io::ErrorKind::InvalidInput.into()); }
        let set = own(linux::epoll_create1(CLOEXEC))?;
        let bell = own(linux::eventfd2(0, CLOEXEC | NONBLOCK))?;
        watch(&set, bell.as_raw_fd(), BELL, EPOLLIN | EPOLLET)?;
        let shared = Arc::new(Shared {
            inbox: Mutex::new(Inbox { jobs: Vec::new(), gone: false, resumed: false, closing: false, asleep: false, ended: false }),
            bell: File::from(bell), ended: Condvar::new(), hosts: AtomicUsize::new(0),
        });
        let mut engine = Engine {
            shared: shared.clone(), set, options, most, usual, layer, connector, lookups: Arc::new(AtomicUsize::new(0)),
            origins: only.into_iter().map(Some).collect(), unused: Vec::new(), names: HashMap::new(),
            fresh: Vec::new(), look: VecDeque::new(), queue: VecDeque::new(), turns: None,
            openings: Vec::new(), opened: 0, seats: Vec::new(), vacant: Vec::new(), idle: Vec::new(), again: Vec::new(), go: Vec::new(),
            open: 0, soonest: None, closing: false, woken: Vec::new(),
        };
        std::thread::Builder::new().spawn(move || engine.run())?;
        Ok(Self { shared, usual, max_body: options.client.max_request_body_bytes, again: options.send_idempotent_again })
    }

    fn stream(&self, authority: &str, host: Option<(String, u16)>, request: &ClientRequest<'_>, mut streams: ClientStreams) -> ClientExchange {
        let ticket = Arc::new(Ticket::new(None));
        let mut bytes = Vec::new();
        let encoded = {
            let upload = streams.source.as_mut().map(|source| ClientUpload { source: &mut **source, length: streams.length, trailers: None });
            request.encode_into(&mut bytes, authority, upload.as_ref(), self.max_body)
        };
        if request.expect_continue || request.interim.is_some() || encoded.is_none() {
            return ClientExchange::refused();
        }
        let head = bytes.len();
        bytes.extend_from_slice(request.body);
        let repeat = self.again && streams.source.is_none() && idempotent(request);
        let ClientStreams { source, length, sink } = streams;
        let streams = if source.is_none() && sink.is_none() { None } else {
            Some(Box::new(Streams {
                source: source.filter(|_| length != Some(0)), sink, chunked: length.is_none(), left: length.unwrap_or(self.max_body),
                overhead: message::CHUNK_OVERHEAD - b"0\r\n\r\n".len(), endless: self.max_body > message::MAX_BODY, part: Vec::new(), sent: 0,
            }))
        };
        let job = Job { ticket: ticket.clone(), origin: 0, host, bytes, head, close: request.close, since: Instant::now(), begun: false, repeat, until: None, streams };
        let mut late = None;
        self.shared.tell(|inbox| if inbox.closing { late = Some(job); } else { inbox.jobs.push(job); });
        drop(late);
        ClientExchange { ticket, shared: Some(self.shared.clone()) }
    }

    fn close(&self) { self.shared.tell(|inbox| inbox.closing = true); }

    fn wait_closed(&self) {
        let inbox = self.shared.inbox.lock().unwrap();
        let _inbox = self.shared.ended.wait_while(inbox, |it| !it.ended).unwrap();
    }
}

impl ClientExchange {
    fn refused() -> Self { Self { ticket: Arc::new(Ticket::new(Some(Err(ClientPoolError::Refused)))), shared: None } }

    /// For the source and the sink of this request. Take it before you await.
    pub fn resumer(&self) -> ClientResume { ClientResume { ticket: self.ticket.clone(), shared: self.shared.clone() } }
}

impl Future for ClientExchange {
    type Output = Result<ClientReply, ClientPoolError>;

    fn poll(mut self: Pin<&mut Self>, context: &mut Context<'_>) -> Poll<Self::Output> {
        let result = {
            let mut cell = self.ticket.cell.lock().unwrap();
            let result = cell.result.take();
            if result.is_none() { cell.waker = Some(context.waker().clone()); }
            result
        };
        let Some(result) = result else { return Poll::Pending; };
        self.shared = None;
        Poll::Ready(result)
    }
}

impl Drop for ClientExchange {
    fn drop(&mut self) {
        let Some(shared) = self.shared.take() else { return; };
        if self.ticket.cell.lock().unwrap().result.is_some() { return; }
        self.ticket.gone.store(true, Ordering::Release);
        shared.tell(|inbox| inbox.gone = true);
    }
}

// ---- The thread that owns the sockets ----

struct Seat {
    // Changes whenever a connection leaves, so a late event finds nobody.
    turn: u32,
    link: Option<Link>,
}

struct Link {
    wire: Wire,
    origin: usize,
    // It answered a request before.
    served: bool,
    // None while idle.
    work: Option<Work>,
}

struct Work {
    job: Job,
    sent: usize,
    // The peer stopped reading, or its refusal made us stop.
    write_error: Option<io::Error>,
    stopped: bool,
    deadline: Option<Instant>,
    // Some byte came back.
    heard: bool,
    reply: Reply,
}

// Marks the token of an opening. A seat's index never gets this far.
const OPENING: u64 = 1 << 31;

// A host that is in use, or the only address of a pool.
struct Origin {
    // None for the one that stays.
    name: Option<String>,
    // For the layer.
    host: String,
    target: ClientConnect,
    // Connections, those on their way and requests in the queue. Each request
    // that runs or is in the queue has one of them.
    places: usize,
    // Requests without a place. First come, first served.
    waiting: VecDeque<Job>,
}

struct Engine {
    shared: Arc<Shared>,
    set: OwnedFd,
    // The limit for each host is in here.
    options: ClientPoolOptions,
    // Connections to all hosts together.
    most: usize,
    usual: u16,
    layer: Option<Box<dyn ClientLayer>>,
    connector: Option<Box<Connector>>,
    // Threads that look a name up, for all hosts together.
    lookups: Arc<AtomicUsize>,
    origins: Vec<Option<Origin>>,
    unused: Vec<usize>,
    names: HashMap<String, usize>,
    // Requests that nobody has looked at yet, and origins that may let one in.
    fresh: Vec<Job>,
    look: VecDeque<usize>,
    // Those that have a place of their host and need a connection.
    queue: VecDeque<Job>,
    // No request that waits for a turn gives up before this.
    turns: Option<Instant>,
    // Connections on their way, each with the number in its token.
    openings: Vec<(u64, Dial, Job)>,
    opened: u64,
    seats: Vec<Seat>,
    vacant: Vec<usize>,
    // The one used last is at the end.
    idle: Vec<(usize, Instant)>,
    // Connections that had more to read when their turn ended.
    again: Vec<u64>,
    // Connections whose source or sink may have more to do.
    go: Vec<u64>,
    // Counts the openings too.
    open: usize,
    // No running exchange ends before this.
    soonest: Option<Instant>,
    closing: bool,
    woken: Vec<Waker>,
}

// A connection on its way. The second is there while a layer starts on the open socket.
struct Dial { opening: Opening, layer: Option<(i32, Box<dyn LayeredSocket>)> }

// The brackets of an IPv6 address belong to the authority.
fn bare(host: &str) -> &str { host.trim_start_matches('[').trim_end_matches(']') }

// If the loop ever dies, nobody may wait for it.
impl Drop for Engine {
    fn drop(&mut self) {
        let jobs = match self.shared.inbox.lock() {
            Ok(mut inbox) => {
                inbox.closing = true;
                inbox.ended = true;
                std::mem::take(&mut inbox.jobs)
            }
            Err(_) => Vec::new(),
        };
        self.shared.ended.notify_all();
        drop(jobs);
    }
}

fn after(now: Instant, wait: Duration) -> Option<Instant> { now.checked_add(wait) }

fn due(time: Option<Instant>, now: Instant) -> bool { time.is_some_and(|it| it <= now) }

fn earlier(a: Option<Instant>, b: Option<Instant>) -> Option<Instant> {
    match (a, b) {
        (Some(a), Some(b)) => Some(a.min(b)),
        (a, None) => a,
        (None, b) => b,
    }
}

pub(crate) fn own(fd: isize) -> io::Result<OwnedFd> {
    if fd < 0 { return Err(os_error(fd)); }
    let Ok(fd) = i32::try_from(fd) else { return Err(io::ErrorKind::Other.into()); };
    // SAFETY: the kernel has just returned this descriptor and nobody else
    // knows it.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

pub(crate) fn event(events: u32, data: u64) -> [u8; 12] {
    let [a, b, c, d] = events.to_le_bytes();
    let [e, f, g, h, i, j, k, l] = data.to_le_bytes();
    [a, b, c, d, e, f, g, h, i, j, k, l]
}

pub(crate) fn watch(set: &OwnedFd, fd: i32, data: u64, events: u32) -> io::Result<()> {
    let entry = event(events, data);
    let result = linux::epoll_ctl_add(set.as_raw_fd() as u32, EPOLL_CTL_ADD, fd as u32, Some(&entry));
    if result < 0 { Err(os_error(result)) } else { Ok(()) }
}

// Start to connect. The socket becomes writable when that has ended.
pub(crate) fn dial(address: SocketAddr) -> io::Result<TcpStream> {
    const STREAM: u32 = 1;
    let mut name = [0u8; 28];
    name[2..4].copy_from_slice(&address.port().to_be_bytes());
    let (family, size) = match address {
        SocketAddr::V4(it) => { name[4..8].copy_from_slice(&it.ip().octets()); (2u16, 16u32) }
        SocketAddr::V6(it) => {
            name[4..8].copy_from_slice(&it.flowinfo().to_be_bytes());
            name[8..24].copy_from_slice(&it.ip().octets());
            name[24..28].copy_from_slice(&it.scope_id().to_ne_bytes());
            (10, 28)
        }
    };
    name[..2].copy_from_slice(&family.to_ne_bytes());
    let socket = own(linux::socket(u32::from(family), STREAM | CLOEXEC | NONBLOCK, 0))?;
    let result = linux::connect(socket.as_raw_fd() as u32, Some(&name[..size as usize]), size);
    if result < 0 {
        let error = os_error(result);
        if error.raw_os_error() != Some(EINPROGRESS) { return Err(error); }
    }
    let socket = TcpStream::from(socket);
    socket.set_nodelay(true)?;
    Ok(socket)
}

impl Engine {
    fn run(&mut self) {
        let mut scratch = vec![0u8; SCRATCH];
        let mut entries = [0u8; EVENTS * 12];
        loop {
            let now = Instant::now();
            let news = self.collect();
            self.expire(now);
            self.dispatch(now);
            // Dispatch looked first. Only then may a wait run out.
            while due(self.turns, now) {
                self.give_up(now);
                // One that gives up a place of its host lets the next one in.
                self.dispatch(now);
            }
            for waker in self.woken.drain(..) { waker.wake(); }
            if self.closing && self.open == 0 { return; }
            let wait = if news || !self.again.is_empty() || !self.go.is_empty() { 0 } else { self.sleep(now) };
            let count = linux::epoll_wait(self.set.as_raw_fd() as u32, &mut entries, EVENTS as u32, wait);
            let now = Instant::now();
            for token in std::mem::take(&mut self.again) { self.ready(token, EPOLLIN, now, &mut scratch); }
            // The event may be long past, so look for everything.
            for token in std::mem::take(&mut self.go) { self.ready(token, EPOLLIN | EPOLLOUT | EPOLLRDHUP, now, &mut scratch); }
            for entry in entries.chunks_exact(12).take(usize::try_from(count).unwrap_or(0)) {
                let &[a, b, c, d, e, f, g, h, i, j, k, l] = entry else { continue; };
                let token = u64::from_le_bytes([e, f, g, h, i, j, k, l]);
                // The bell is edge triggered, so nobody has to empty it.
                if token != BELL { self.ready(token, u32::from_le_bytes([a, b, c, d]), now, &mut scratch); }
            }
        }
    }

    // Milliseconds until the next deadline, rounded up.
    fn sleep(&self, now: Instant) -> u32 {
        let idle = self.idle.first().and_then(|(_, since)| after(*since, self.options.idle_timeout));
        match earlier(self.soonest, earlier(idle, self.turns)) {
            None => u32::MAX,
            Some(time) => {
                let nanos = time.saturating_duration_since(now).as_nanos();
                u32::try_from(nanos.div_ceil(1_000_000)).unwrap_or(u32::MAX).min(i32::MAX as u32)
            }
        }
    }

    // Take what callers left. Returns whether there was anything. Otherwise
    // the next one rings the bell.
    fn collect(&mut self) -> bool {
        let (jobs, gone, resumed, closing) = {
            let mut inbox = self.shared.inbox.lock().unwrap();
            let gone = std::mem::replace(&mut inbox.gone, false);
            let resumed = std::mem::replace(&mut inbox.resumed, false);
            let news = gone || resumed || !inbox.jobs.is_empty() || (inbox.closing && !self.closing);
            inbox.asleep = !news;
            if !news { return false; }
            (std::mem::take(&mut inbox.jobs), gone, resumed, inbox.closing)
        };
        self.fresh.extend(jobs);
        if gone {
            let left = |job: &Job| job.ticket.gone.load(Ordering::Acquire);
            self.fresh.retain(|job| !left(job));
            for origin in self.origins.iter_mut().flatten() { origin.waiting.retain(|job| !left(job)); }
            for at in (0..self.queue.len()).rev() {
                if left(&self.queue[at]) && let Some(job) = self.queue.remove(at) { self.release(job.origin); }
            }
            for at in (0..self.openings.len()).rev() {
                if left(&self.openings[at].2) {
                    let (_, _, job) = self.openings.remove(at);
                    self.open -= 1;
                    self.release(job.origin);
                }
            }
            for index in 0..self.seats.len() {
                let lost = self.seats[index].link.as_ref().and_then(|link| link.work.as_ref())
                    .is_some_and(|work| work.job.ticket.gone.load(Ordering::Acquire));
                if lost { self.hang_up(index); }
            }
        }
        if resumed {
            for (index, seat) in self.seats.iter().enumerate() {
                let Some(work) = seat.link.as_ref().and_then(|link| link.work.as_ref()) else { continue; };
                if work.job.ticket.resumed.swap(false, Ordering::AcqRel) { self.go.push(u64::from(seat.turn) << 32 | index as u64); }
            }
        }
        if closing && !self.closing {
            self.closing = true;
            for job in std::mem::take(&mut self.fresh) { self.answer(job, Err(ClientPoolError::Closed)); }
            for index in 0..self.origins.len() {
                let Some(origin) = self.origins[index].as_mut() else { continue; };
                for job in std::mem::take(&mut origin.waiting) { self.answer(job, Err(ClientPoolError::Closed)); }
            }
            for job in std::mem::take(&mut self.queue) {
                self.release(job.origin);
                self.answer(job, Err(ClientPoolError::Closed));
            }
            for (index, _) in std::mem::take(&mut self.idle) { self.hang_up(index); }
        }
        true
    }

    fn expire(&mut self, now: Instant) {
        while self.idle.first().is_some_and(|(_, since)| due(after(*since, self.options.idle_timeout), now)) {
            let (index, _) = self.idle.remove(0);
            self.hang_up(index);
        }
        if !due(self.soonest, now) { return; }
        for (id, dial, job) in std::mem::take(&mut self.openings) {
            if due(earlier(dial.opening.wake(), job.until), now) { self.open_on(id, dial, job, now); }
            else { self.openings.push((id, dial, job)); }
        }
        let mut soonest = self.openings.iter().fold(None, |it, (_, dial, job)| earlier(it, earlier(dial.opening.wake(), job.until)));
        for index in 0..self.seats.len() {
            let Some(work) = self.seats[index].link.as_ref().and_then(|link| link.work.as_ref()) else { continue; };
            let deadline = work.deadline;
            if due(deadline, now) { self.fail(index, false, io::ErrorKind::TimedOut.into()); }
            else { soonest = earlier(soonest, deadline); }
        }
        self.soonest = soonest;
    }

    // Those who waited too long. This looks at all of them, but only when the
    // first of them may be due.
    fn give_up(&mut self, now: Instant) {
        let limit = self.options.max_wait;
        let mut soonest = None;
        for at in (0..self.queue.len()).rev() {
            let end = after(self.queue[at].since, limit);
            if !due(end, now) { soonest = earlier(soonest, end); continue; }
            let Some(job) = self.queue.remove(at) else { continue; };
            self.release(job.origin);
            self.answer(job, Err(ClientPoolError::Full));
        }
        for index in 0..self.origins.len() {
            while let Some(origin) = self.origins[index].as_mut() {
                let Some(job) = origin.waiting.front() else { break; };
                let end = after(job.since, limit);
                if !due(end, now) { soonest = earlier(soonest, end); break; }
                let Some(job) = origin.waiting.pop_front() else { break; };
                self.answer(job, Err(ClientPoolError::Full));
            }
        }
        self.turns = soonest;
    }

    // Give connections to those who wait, in order.
    fn dispatch(&mut self, now: Instant) {
        self.serve(now);
        while let Some(index) = self.look.pop_front() { self.admit(index, now); }
        for mut job in std::mem::take(&mut self.fresh) {
            match self.find(&mut job) {
                Ok(index) => {
                    job.origin = index;
                    let Some(origin) = self.origins[index].as_mut() else { continue; };
                    origin.waiting.push_back(job);
                    self.admit(index, now);
                }
                Err(error) => self.answer(job, Err(ClientPoolError::Unopened(error))),
            }
            while let Some(index) = self.look.pop_front() { self.admit(index, now); }
        }
    }

    // The origin that a request names, new or not. A pool has only one.
    fn find(&mut self, job: &mut Job) -> io::Result<usize> {
        let (Some((host, port)), Some(connector)) = (job.host.take(), self.connector.as_ref()) else { return Ok(0); };
        let name = client_hosts::spell(&host, port, self.usual);
        if let Some(&index) = self.names.get(&name) { return Ok(index); }
        let mut target = connector(bare(&host), port)?;
        target.share_lookups(self.lookups.clone(), self.most.saturating_mul(2));
        let origin = Some(Origin { name: Some(name.clone()), host: bare(&host).to_owned(), target, places: 0, waiting: VecDeque::new() });
        let index = match self.unused.pop() {
            Some(index) => { self.origins[index] = origin; index }
            None => { self.origins.push(origin); self.origins.len() - 1 }
        };
        self.names.insert(name, index);
        self.shared.hosts.fetch_add(1, Ordering::AcqRel);
        Ok(index)
    }

    // One place of a host is free, after its connection has closed. A host
    // without a place and without a request is forgotten.
    fn release(&mut self, index: usize) {
        let Some(origin) = self.origins[index].as_mut() else { return; };
        origin.places -= 1;
        if !origin.waiting.is_empty() { self.look.push_back(index); }
        else if origin.places == 0 && let Some(name) = origin.name.take() {
            self.names.remove(&name);
            self.origins[index] = None;
            self.unused.push(index);
            self.shared.hosts.fetch_sub(1, Ordering::AcqRel);
        }
    }

    // Let requests of one host in, as far as its own limit goes. While somebody
    // is in the queue no connection is idle, so an idle one is free to take.
    fn admit(&mut self, index: usize, now: Instant) {
        while let Some(origin) = self.origins[index].as_mut() {
            if origin.waiting.is_empty() { return; }
            let idle = self.last_idle(index);
            let Some(origin) = self.origins[index].as_mut() else { return; };
            if idle.is_none() && origin.places >= self.options.max_connections {
                self.turns = earlier(self.turns, origin.waiting.front().and_then(|job| after(job.since, self.options.max_wait)));
                return;
            }
            let Some(job) = origin.waiting.pop_front() else { return; };
            match idle {
                Some(at) => self.reuse(at, job, now),
                None => {
                    origin.places += 1;
                    self.queue.push_back(job);
                    self.serve(now);
                }
            }
        }
    }

    // First come, first served, for all hosts together.
    fn serve(&mut self, now: Instant) {
        while let Some(first) = self.queue.front() {
            let origin = first.origin;
            // It has a place already, and so has the connection.
            if let Some(at) = self.last_idle(origin) {
                let Some(job) = self.queue.pop_front() else { return; };
                if let Some(it) = self.origins[origin].as_mut() { it.places -= 1; }
                self.reuse(at, job, now);
                continue;
            }
            if self.open >= self.most {
                // The one that has been idle longest makes room, whoever's it is.
                if self.idle.is_empty() {
                    self.turns = earlier(self.turns, after(first.since, self.options.max_wait));
                    return;
                }
                let (index, _) = self.idle.remove(0);
                self.hang_up(index);
            }
            let Some(job) = self.queue.pop_front() else { return; };
            self.connect(job, now);
        }
    }

    // The connection of an origin that was used last.
    fn last_idle(&self, origin: usize) -> Option<usize> {
        self.idle.iter().rposition(|(index, _)| self.seats[*index].link.as_ref().is_some_and(|link| link.origin == origin))
    }

    fn reuse(&mut self, at: usize, job: Job, now: Instant) {
        let (index, _) = self.idle.remove(at);
        // RFC 9112 §9.2. What the peer said or did while the connection
        // was idle belongs to no request. Nothing was sent yet, so a new
        // connection may carry this one. It takes over the place.
        let quiet = self.seats[index].link.as_mut().is_some_and(|link| link.wire.quiet());
        if quiet { return self.begin(index, job, now); }
        self.vacate(index);
        self.connect(job, now);
    }

    // The job has a place of its host.
    fn connect(&mut self, job: Job, now: Instant) {
        self.opened = (self.opened + 1) % (1 << 32);
        let id = self.opened;
        let Some(origin) = self.origins[job.origin].as_ref() else { return; };
        let started = origin.target.start(now).and_then(|opening| {
            watch(&self.set, opening.set.as_raw_fd(), id << 32 | OPENING, EPOLLIN)?;
            Ok(opening)
        });
        match started {
            Ok(opening) => { self.open += 1; self.open_on(id, Dial { opening, layer: None }, job, now); }
            Err(error) => self.unopened(job, error),
        }
    }

    // The first try of a repeated request may have reached the origin.
    fn unopened(&mut self, job: Job, error: io::Error) {
        let result = if job.until.is_some() { ClientPoolError::Failed { fault: ClientFault::Ended, error } } else { ClientPoolError::Unopened(error) };
        self.release(job.origin);
        self.answer(job, Err(result));
    }

    // Go on with a connection that is on its way. Once it is open, the request
    // that waited for it is the first to use it.
    fn open_on(&mut self, id: u64, mut dial: Dial, job: Job, now: Instant) {
        if due(job.until, now) {
            self.open -= 1;
            self.release(job.origin);
            return self.answer(job, Err(failed(false, io::ErrorKind::TimedOut.into())));
        }
        let (socket, wire) = match self.step(&mut dial, job.origin, now) {
            Ok(Some(open)) => open,
            Ok(None) => {
                self.soonest = earlier(self.soonest, earlier(dial.opening.wake(), job.until));
                self.openings.push((id, dial, job));
                return;
            }
            Err(error) => {
                drop(dial);
                self.open -= 1;
                return self.unopened(job, error);
            }
        };
        drop(dial);
        let index = self.vacant.pop().unwrap_or_else(|| {
            self.seats.push(Seat { turn: 0, link: None });
            self.seats.len() - 1
        });
        let token = u64::from(self.seats[index].turn) << 32 | index as u64;
        if let Err(error) = watch(&self.set, socket, token, EPOLLIN | EPOLLOUT | EPOLLRDHUP | EPOLLET) {
            self.vacant.push(index);
            self.open -= 1;
            return self.unopened(job, error);
        }
        self.seats[index].link = Some(Link { wire, origin: job.origin, served: false, work: None });
        self.begin(index, job, now);
    }

    // The number of the socket, and the connection once a request may go out.
    fn step(&self, dial: &mut Dial, origin: usize, now: Instant) -> io::Result<Option<(i32, Wire)>> {
        let Some(origin) = self.origins[origin].as_ref() else { return Err(io::ErrorKind::Other.into()); };
        if dial.layer.is_none() {
            let Some(socket) = dial.opening.step(&origin.target, now)? else { return Ok(None); };
            let number = socket.as_raw_fd();
            let Some(layer) = &self.layer else { return Ok(Some((number, Wire::Plain(socket)))); };
            dial.layer = Some((number, layer.start(&origin.host, socket)?));
        }
        let Some((number, layered)) = dial.layer.as_mut() else { return Ok(None); };
        // Here only the deadline is left to wake for.
        let state = layered.shake()?;
        let events = match state { LayerState::Open => 0, LayerState::NeedsRead => EPOLLIN | EPOLLRDHUP, LayerState::NeedsWrite => EPOLLOUT };
        dial.opening.keep(*number, events)?;
        if events != 0 { return if due(dial.opening.wake(), now) { Err(io::ErrorKind::TimedOut.into()) } else { Ok(None) }; }
        Ok(dial.layer.take().map(|(number, layered)| (number, Wire::Layered(layered))))
    }

    // From here on the peer may have acted on the request, so an error goes to
    // its caller and nothing is sent again.
    fn begin(&mut self, index: usize, mut job: Job, now: Instant) {
        job.begun = true;
        let deadline = earlier(after(now, self.options.client.write_timeout), job.until);
        self.soonest = earlier(self.soonest, deadline);
        let limit = self.options.client.max_response_body_bytes;
        // A reply kept in memory never gets the larger limit of a stream.
        let limit = if job.streams.as_ref().is_some_and(|it| it.sink.is_some()) { limit } else { limit.min(message::MAX_BODY) };
        let reply = Reply::new(self.options.client.max_interim, limit);
        let Some(link) = self.seats[index].link.as_mut() else { return; };
        link.work = Some(Work { job, sent: 0, write_error: None, stopped: false, deadline, heard: false, reply });
        self.write(index, now);
    }

    fn write(&mut self, index: usize, now: Instant) {
        let token = u64::from(self.seats[index].turn) << 32 | index as u64;
        let Some(link) = self.seats[index].link.as_mut() else { return; };
        let Some(work) = link.work.as_mut() else { return; };
        let before = work.sent;
        let mut parts = 0;
        while work.writing() {
            let whole = work.sent == work.job.bytes.len();
            let rest = match work.job.streams.as_mut().filter(|_| whole) {
                None => &work.job.bytes[work.sent..],
                Some(streams) => {
                    if streams.sent == streams.part.len() {
                        if parts == PARTS { self.go.push(token); break; }
                        parts += 1;
                        match streams.fill() {
                            Ok(()) => {}
                            Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,
                            Err(error) => return self.fail(index, true, error),
                        }
                    }
                    &streams.part[streams.sent..]
                }
            };
            match link.wire.write(rest) {
                Ok(0) => work.write_error = Some(io::ErrorKind::WriteZero.into()),
                Ok(count) => match work.job.streams.as_mut().filter(|_| whole) {
                    None => work.sent += count,
                    Some(streams) => streams.sent += count,
                },
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,
                Err(error) => work.write_error = Some(error),
            }
        }
        let head = work.job.head;
        if work.sent < head {
            if let Some(error) = work.write_error.take() { self.fail(index, false, error); }
            return;
        }
        // One deadline covers the whole reply, and starts once the head is out.
        if before < head {
            work.deadline = earlier(after(now, self.options.client.read_timeout), work.job.until);
            self.soonest = earlier(self.soonest, work.deadline);
        }
        self.settle(index, now);
    }

    fn ready(&mut self, token: u64, events: u32, now: Instant, scratch: &mut [u8]) {
        if token & OPENING != 0 {
            let Some(at) = self.openings.iter().position(|(id, _, _)| *id == token >> 32) else { return; };
            let (id, dial, job) = self.openings.swap_remove(at);
            return self.open_on(id, dial, job, now);
        }
        let index = (token & u64::from(u32::MAX)) as usize;
        let Some(seat) = self.seats.get_mut(index) else { return; };
        if seat.turn != (token >> 32) as u32 { return; }
        let Some(link) = seat.link.as_mut() else { return; };
        let Some(work) = link.work.as_mut() else {
            // Bytes or an end that nobody asked for. A bare writable event is
            // left over from the last request.
            if events & (EPOLLIN | EPOLLRDHUP | EPOLLHUP | EPOLLERR) != 0
                && !link.wire.quiet()
            {
                self.idle.retain(|(it, _)| *it != index);
                self.hang_up(index);
            }
            return;
        };
        // A late success is not a success.
        if due(work.deadline, now) { return self.fail(index, false, io::ErrorKind::TimedOut.into()); }
        if events & EPOLLOUT != 0 && work.writing() {
            self.write(index, now);
            // That may have ended the exchange.
            let same = self.seats[index].turn == (token >> 32) as u32;
            if !same { return; }
        }
        if events & (EPOLLIN | EPOLLRDHUP | EPOLLHUP | EPOLLERR) != 0 { self.read(index, token, events, now, scratch); }
    }

    fn read(&mut self, index: usize, token: u64, events: u32, now: Instant, scratch: &mut [u8]) {
        let Some(link) = self.seats[index].link.as_mut() else { return; };
        let Some(work) = link.work.as_mut() else { return; };
        for _ in 0..TURNS {
            // Read more only once the caller took everything so far.
            match work.deliver() {
                Ok(true) => {}
                Ok(false) => return,
                Err(error) => return self.fail(index, true, error),
            }
            if work.job.streams.is_some() && work.reply.complete() { return self.settle(index, now); }
            let count = match link.wire.read(scratch) {
                Ok(count) => count,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => return,
                Err(error) => return self.fail(index, false, error),
            };
            work.heard |= count != 0;
            let writing = work.writing();
            let step = {
                let line = &work.job.bytes;
                let end = line.iter().position(|&b| b == b' ').unwrap_or(0);
                let method = std::str::from_utf8(&line[..end]).unwrap_or("");
                if count == 0 { work.reply.end() } else { work.reply.feed(&scratch[..count], method, writing) }
            };
            if work.reply.refused && !work.stopped {
                // RFC 9112 §9.5. The peer can wait for our FIN before it
                // finishes the error.
                work.stopped = true;
                link.wire.finish();
            }
            match step {
                None if count == 0 => return self.fail(index, false, io::ErrorKind::UnexpectedEof.into()),
                None => return self.fail(index, false, io::ErrorKind::InvalidData.into()),
                Some(complete) => match work.deliver() {
                    Ok(_) if complete => return self.settle(index, now),
                    Ok(true) => {}
                    Ok(false) => return,
                    Err(error) => return self.fail(index, true, error),
                },
            }
            // A short read emptied the socket. What comes later is a new
            // event, but an end reported with these bytes is not. A layer may hold more.
            if link.wire.plain() && count < scratch.len() && events & (EPOLLRDHUP | EPOLLHUP | EPOLLERR) == 0 { return; }
        }
        self.again.push(token);
    }

    // Finish once the reply is complete and the request is out.
    fn settle(&mut self, index: usize, now: Instant) {
        let Some(link) = self.seats[index].link.as_mut() else { return; };
        let Some(work) = link.work.as_mut() else { return; };
        if !work.reply.complete() || work.writing() || work.undelivered() { return; }
        if !work.stopped {
            if let Some(error) = work.write_error.take() { return self.fail(index, false, error); }
        }
        let Some(mut work) = link.work.take() else { return; };
        link.served = true;
        let Some(head) = work.reply.head.take() else { return; };
        let reply = ClientReply {
            status: head.status, headers: head.fields, body: std::mem::take(&mut work.reply.body),
            trailers: std::mem::take(&mut work.reply.trailers),
        };
        // RFC 9112 §§9.2, 9.6. Read-ahead has no owner, and nothing may follow
        // a request that said close.
        let again = !work.job.close && outbound::client_reuse(head.close || work.stopped, work.reply.kept.len()) == 1;
        if again && !self.closing {
            self.idle.push((index, now));
            self.look.push_back(work.job.origin);
        } else { self.hang_up(index); }
        self.answer(work.job, Ok(reply));
    }

    fn fail(&mut self, index: usize, local: bool, error: io::Error) {
        let served = self.seats[index].link.as_ref().is_some_and(|link| link.served);
        let work = self.seats[index].link.as_mut().and_then(|link| link.work.take());
        // Close first, so that the place is free only afterwards.
        let origin = self.vacate(index);
        let Some(mut work) = work else { return; };
        // RFC 9112 §9.3.1 and RFC 9110 §9.2.2. The origin may close an idle connection just
        // as a request arrives. On one that never served, or after any byte, it is
        // something else. Nobody else can take the place in between.
        if work.job.repeat && served && !work.heard && !local && ended(&error) && !self.closing {
            work.job.repeat = false;
            work.job.until = work.deadline;
            return self.connect(work.job, Instant::now());
        }
        if let Some(origin) = origin { self.release(origin); }
        self.answer(work.job, Err(failed(local, error)));
    }

    fn hang_up(&mut self, index: usize) {
        if let Some(origin) = self.vacate(index) { self.release(origin); }
    }

    // Close a connection. Its origin still counts the place.
    fn vacate(&mut self, index: usize) -> Option<usize> {
        let seat = &mut self.seats[index];
        let link = seat.link.take()?;
        let origin = link.origin;
        drop(link);
        seat.turn = seat.turn.wrapping_add(1);
        self.vacant.push(index);
        self.open -= 1;
        Some(origin)
    }

    fn answer(&mut self, job: Job, result: Result<ClientReply, ClientPoolError>) {
        self.woken.extend(job.ticket.finish(result));
    }
}

impl Work {
    fn writing(&self) -> bool {
        !self.stopped && self.write_error.is_none()
            && (self.sent < self.job.bytes.len() || self.job.streams.as_ref().is_some_and(|streams| streams.writing()))
    }

    fn undelivered(&self) -> bool {
        !self.reply.body.is_empty() && self.job.streams.as_ref().is_some_and(|streams| streams.sink.is_some())
    }

    // Hand the content so far to the sink. False if the sink has to wait.
    fn deliver(&mut self) -> io::Result<bool> {
        let Some(sink) = self.job.streams.as_mut().and_then(|streams| streams.sink.as_mut()) else { return Ok(true); };
        while self.reply.given < self.reply.body.len() {
            match sink.write(&self.reply.body[self.reply.given..]) {
                Ok(0) => return Err(io::ErrorKind::WriteZero.into()),
                Ok(count) => self.reply.given += count,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => return Ok(false),
                Err(error) => return Err(error),
            }
        }
        self.reply.taken += self.reply.body.len();
        self.reply.body.clear();
        self.reply.given = 0;
        Ok(true)
    }
}

// ---- A reply that arrives in pieces ----

// The blocking client's parser reads whole lines. This one collects a whole
// section, by the same line rule, and hands it to that parser. So both accept
// the same replies.
struct Reply {
    // The part of a section that has arrived. Once the reply is complete, what
    // came after it.
    kept: Vec<u8>,
    stage: Stage,
    interim: usize,
    limit: usize,
    refused: bool,
    head: Option<Head>,
    body: Vec<u8>,
    // For a sink, how much of the body it has, and how much it had before that.
    given: usize,
    taken: usize,
    trailers: Fields,
}

enum Stage {
    Head(Scan),
    Fixed(usize),
    Eof,
    Size(Scan, Chunks),
    Data(usize, Chunks),
    Trailers(Scan),
    Done,
}

struct Scan {
    at: usize,
    after_cr: bool,
    // Bytes in the current line, and lines so far.
    line: usize,
    lines: usize,
    ends: Ends,
}

#[derive(Clone, Copy)]
enum Ends {
    // An empty line ends a head or trailer section.
    Blank,
    // The first chunk size is a line.
    Line,
    // Every other one comes after the CRLF of the last chunk.
    AfterData,
}

impl Scan {
    fn new(ends: Ends) -> Self { Self { at: 0, after_cr: false, line: 0, lines: 0, ends } }

    // Look at bytes not seen before. Returns the size of the section once it
    // is complete, 0 while it is not, and None if no section can start so.
    fn run(&mut self, section: &[u8]) -> Option<usize> {
        while let Some(&byte) = section.get(self.at) {
            self.at += 1;
            if self.at > message::SECTION + message::LINE_WIRE { return None; }
            match line_table::step(byte, self.after_cr) {
                1 => {
                    let room = if matches!(self.ends, Ends::AfterData) && self.lines == 0 { 0 } else { message::LINE_WIRE - 2 };
                    if self.line == room { return None; }
                    self.line += 1;
                }
                2 => self.after_cr = true,
                3 => {
                    self.lines += 1;
                    let end = match self.ends {
                        Ends::Blank => self.line == 0,
                        Ends::Line => true,
                        Ends::AfterData => self.lines == 2,
                    };
                    if end { return Some(self.at); }
                    self.after_cr = false;
                    self.line = 0;
                }
                _ => return None,
            }
        }
        Some(0)
    }
}

impl Reply {
    fn new(interim: usize, limit: usize) -> Self {
        Self { kept: Vec::new(), stage: Stage::Head(Scan::new(Ends::Blank)), interim, limit,
               refused: false, head: None, body: Vec::new(), given: 0, taken: 0, trailers: Vec::new() }
    }

    fn complete(&self) -> bool { matches!(self.stage, Stage::Done) }

    // The peer closed. Only a reply without a length may end like this.
    fn end(&mut self) -> Option<bool> {
        if !matches!(self.stage, Stage::Eof) { return None; }
        self.stage = Stage::Done;
        Some(true)
    }

    // Some(true) once the reply is complete. None if it is not valid.
    fn feed(&mut self, data: &[u8], method: &str, writing: bool) -> Option<bool> {
        if self.kept.is_empty() {
            let used = self.advance(data, method, writing)?;
            self.kept.extend_from_slice(&data[used..]);
        } else {
            let mut all = std::mem::take(&mut self.kept);
            all.extend_from_slice(data);
            let used = self.advance(&all, method, writing)?;
            // Without progress nothing moves, so a slow section costs no copies.
            if used > 0 { all.drain(..used); }
            self.kept = all;
        }
        Some(self.complete())
    }

    // Returns how much was used. The rest starts a section that is not complete.
    fn advance(&mut self, data: &[u8], method: &str, writing: bool) -> Option<usize> {
        let mut at = 0;
        loop {
            let rest = &data[at..];
            match std::mem::replace(&mut self.stage, Stage::Done) {
                Stage::Done => return Some(at),
                Stage::Head(mut scan) => {
                    let size = scan.run(rest)?;
                    if size == 0 { self.stage = Stage::Head(scan); return Some(at); }
                    at += size;
                    self.stage = self.begin(&rest[..size], method, writing)?;
                }
                Stage::Fixed(left) => {
                    let count = left.min(rest.len());
                    self.body.extend_from_slice(&rest[..count]);
                    at += count;
                    if count < left { self.stage = Stage::Fixed(left - count); return Some(at); }
                }
                Stage::Eof => {
                    if rest.len() > self.limit - self.taken - self.body.len() { return None; }
                    self.body.extend_from_slice(rest);
                    self.stage = Stage::Eof;
                    return Some(data.len());
                }
                Stage::Size(mut scan, mut chunks) => {
                    let size = scan.run(rest)?;
                    if size == 0 { self.stage = Stage::Size(scan, chunks); return Some(at); }
                    at += size;
                    let mut section = &rest[..size];
                    let count = chunks.next(&mut section)?;
                    if !section.is_empty() { return None; }
                    self.stage = if count == 0 { Stage::Trailers(Scan::new(Ends::Blank)) } else { Stage::Data(count, chunks) };
                }
                Stage::Data(left, chunks) => {
                    let count = left.min(rest.len());
                    self.body.extend_from_slice(&rest[..count]);
                    at += count;
                    if count < left { self.stage = Stage::Data(left - count, chunks); return Some(at); }
                    self.stage = Stage::Size(Scan::new(Ends::AfterData), chunks);
                }
                Stage::Trailers(mut scan) => {
                    let size = scan.run(rest)?;
                    if size == 0 { self.stage = Stage::Trailers(scan); return Some(at); }
                    at += size;
                    let mut section = &rest[..size];
                    self.trailers = message::read_trailers(&mut section, &mut false)?;
                    if !section.is_empty() { return None; }
                }
            }
        }
    }

    // The same decisions as receive() and pump() in the blocking client.
    fn begin(&mut self, mut section: &[u8], method: &str, writing: bool) -> Option<Stage> {
        let mut line = Vec::new();
        if !message::line(&mut section, &mut line, message::LINE_WIRE)? { return None; }
        let head = message::read_head(&mut section, &line, Some(method))?;
        if !section.is_empty() || head.status == 101 { return None; }
        if head.status < 200 {
            self.interim = self.interim.checked_sub(1)?;
            return Some(Stage::Head(Scan::new(Ends::Blank)));
        }
        self.refused = outbound::stop_upload(head.status, writing) == 1;
        self.limit = message::response_limit(head.status, self.limit);
        if head.unsupported || head.too_large { return None; }
        let stage = match head.mode {
            Mode::Empty | Mode::Switch => Stage::Done,
            Mode::Fixed if head.size > self.limit => return None,
            Mode::Fixed => Stage::Fixed(head.size),
            Mode::Eof => Stage::Eof,
            Mode::Chunks => Stage::Size(Scan::new(Ends::Line), Chunks::new(self.limit)),
            Mode::Reject => return None,
        };
        self.head = Some(head);
        Some(stage)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Both clients must agree on every reply, however it is cut.
    #[test]
    fn agrees_with_the_blocking_parser() {
        let replies: [&[u8]; 22] = [
            b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok",
            b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nokHTTP/1.1",
            b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n",
            b"HTTP/1.1 103 Hints\r\nLink: a\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 1\r\n\r\nx",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n1;x=y\r\nd\r\n0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n0\r\nX: y\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabcd\r\n0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\nabc\r\n0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n0\r\nHost: a\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n\r\n0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nffffffffffffffffff\r\n",
            b"HTTP/1.1 200 OK\r\n\r\nuntil the end",
            b"HTTP/1.1 204 No Content\r\n\r\n",
            b"HTTP/1.1 205 Reset\r\nContent-Length: 0\r\n\r\n",
            b"HTTP/1.1 205 Reset\r\nContent-Length: 1\r\n\r\nx",
            b"HTTP/1.1 101 Switching\r\nConnection: upgrade\r\nUpgrade: x\r\n\r\n",
            b"HTTP/1.1 200 OK\nContent-Length: 2\r\n\r\nok",
            b"HTTP/1.1 200 OK\r\nContent-Length: 2x\r\n\r\nok",
            b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nok",
            b"HTTP/1.1 200 OK\r\nContent-Length: 99999999999\r\n\r\n",
            b"\r\nHTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 2\r\n\r\nok",
        ];
        for (number, bytes) in replies.iter().enumerate() {
            let expected = blocking(bytes);
            for step in [1, 2, 3, 7, bytes.len()] {
                assert_eq!(pieces(bytes, step), expected, "reply {number} in pieces of {step}");
            }
        }
    }

    type Outcome = Option<(usize, bool, Vec<u8>, usize, usize)>;

    // Status, close, content, trailers and the bytes left over.
    fn blocking(bytes: &[u8]) -> Outcome {
        let mut input = bytes;
        let mut line = Vec::new();
        loop {
            if !message::line(&mut input, &mut line, message::LINE_WIRE)? { return None; }
            let head = message::read_head(&mut input, &line, Some("GET"))?;
            if head.status == 101 { return None; }
            if head.status < 200 { continue; }
            let mut body = Vec::new();
            let trailers = message::download(&mut input, &head, &mut body, message::MAX_BODY)?;
            return Some((head.status, head.close, body, trailers.len(), input.len()));
        }
    }

    fn pieces(bytes: &[u8], step: usize) -> Outcome {
        let mut reply = Reply::new(16, message::MAX_BODY);
        let mut parts = bytes.chunks(step);
        while !reply.complete() {
            match parts.next() {
                Some(part) => { reply.feed(part, "GET", false)?; }
                None => { reply.end()?; }
            }
        }
        let left = reply.kept.len() + parts.map(<[u8]>::len).sum::<usize>();
        let head = reply.head?;
        Some((head.status, head.close, reply.body, reply.trailers.len(), left))
    }
}
