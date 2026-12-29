//! Connecting by host name. See spec/CLIENT-CONNECT.md.
use crate::async_pool::{dial, event, own, watch, CLOEXEC, EPOLLIN, EPOLLOUT, NONBLOCK};
use std::fs::File;
use std::io::{self, Write};
use std::net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr, TcpStream, ToSocketAddrs};
use std::os::fd::{AsRawFd, OwnedFd};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::time::{Duration, Instant};

#[cfg(feature = "contracts")]
use std::os::linux;
#[cfg(not(feature = "contracts"))]
use crate::shutdown::linux;
use crate::shutdown::os_error;

// One answer cannot make us try addresses without end.
const MAX_ADDRESSES: usize = 16;
const EPOLL_CTL_MOD: u32 = 3;
const BELL: u64 = u64::MAX;

type Allow = dyn Fn(IpAddr) -> bool + Send + Sync;
type Resolve = dyn Fn(&str) -> io::Result<Vec<IpAddr>> + Send + Sync;

pub struct ClientConnectOptions {
    /// One limit for the lookup and all attempts together.
    pub limit: Duration,
    /// How long one address may be tried alone. After that the next is tried
    /// beside it (RFC 8305).
    pub attempt_delay: Duration,
    /// Asked for each address just before a connection to it starts, after the
    /// lookup. Return false to refuse it. An IPv4 address inside IPv6 arrives as
    /// IPv4. A server that connects to names from outside wants `public_address`.
    /// An async pool calls this on its only thread, so it must not wait.
    pub allow: Option<Box<Allow>>,
    /// Replaces the platform's resolver.
    pub resolve: Option<Box<Resolve>>,
}

impl Default for ClientConnectOptions {
    fn default() -> Self {
        Self { limit: Duration::from_secs(10), attempt_delay: Duration::from_millis(250), allow: None, resolve: None }
    }
}

/// Opens connections to one host name or IP address. Each call looks the name
/// up again and tries its addresses in turn, both families alternately.
pub struct ClientConnect {
    port: u16,
    limit: Duration,
    attempt_delay: Duration,
    allow: Option<Box<Allow>>,
    names: Arc<Names>,
    // One address that needs no lookup and no rule.
    fixed: Option<SocketAddr>,
    // How many lookups run for all hosts of one client, and how many may.
    shared: Option<(Arc<AtomicUsize>, usize)>,
}

// The platform's lookup cannot be stopped, only left alone. Share one that still
// runs, so that a resolver that hangs never holds more than one thread for us.
struct Names {
    host: String,
    resolve: Option<Box<Resolve>>,
    state: Mutex<Lookup>,
}

#[derive(Default)]
struct Lookup {
    running: bool,
    // Those who gave up are gone from here, so a resolver that hangs keeps no
    // descriptors.
    waiting: Vec<Weak<Answer>>,
}

struct Answer {
    bell: File,
    found: Mutex<Option<Result<Vec<IpAddr>, io::ErrorKind>>>,
}

// Also ends the lookup if the caller's resolver panics.
struct Running(Arc<Names>, Result<Vec<IpAddr>, io::ErrorKind>, Option<Counted>);

// One lookup among those of all hosts.
struct Counted(Arc<AtomicUsize>);

impl Counted {
    fn new((count, most): &(Arc<AtomicUsize>, usize)) -> io::Result<Self> {
        let one = Self(count.clone());
        if count.fetch_add(1, Ordering::AcqRel) >= *most { Err(io::ErrorKind::ResourceBusy.into()) } else { Ok(one) }
    }
}

impl Drop for Counted {
    fn drop(&mut self) { self.0.fetch_sub(1, Ordering::AcqRel); }
}

impl Drop for Running {
    fn drop(&mut self) {
        let waiting = {
            let mut state = self.0.state.lock().unwrap();
            state.running = false;
            std::mem::take(&mut state.waiting)
        };
        for answer in waiting.iter().filter_map(Weak::upgrade) {
            *answer.found.lock().unwrap() = Some(self.1.clone());
            let _ = (&answer.bell).write(&1u64.to_le_bytes());
        }
    }
}

impl Names {
    fn resolve(&self) -> io::Result<Vec<IpAddr>> {
        match &self.resolve {
            Some(resolve) => resolve(&self.host),
            None => Ok((self.host.as_str(), 0).to_socket_addrs()?.map(|it| it.ip()).collect()),
        }
    }
}

// Join the lookup that runs, or start one.
fn ask(names: &Arc<Names>, shared: Option<&(Arc<AtomicUsize>, usize)>) -> io::Result<Arc<Answer>> {
    let bell = File::from(own(linux::eventfd2(0, CLOEXEC | NONBLOCK))?);
    let answer = Arc::new(Answer { bell, found: Mutex::new(None) });
    let mut state = names.state.lock().unwrap();
    if !state.running {
        let counted = shared.map(Counted::new).transpose()?;
        let names = names.clone();
        std::thread::Builder::new().spawn(move || {
            let mut running = Running(names.clone(), Err(io::ErrorKind::Other), counted);
            running.1 = names.resolve().map_err(|error| error.kind());
        })?;
        state.running = true;
    }
    state.waiting.retain(|it| it.strong_count() > 0);
    state.waiting.push(Arc::downgrade(&answer));
    Ok(answer)
}

impl ClientConnect {
    pub fn new(host: &str, port: u16, options: ClientConnectOptions) -> io::Result<Self> {
        if host.is_empty() || port == 0 || options.limit.is_zero() || options.attempt_delay.is_zero()
            || Instant::now().checked_add(options.limit).is_none() { return Err(io::ErrorKind::InvalidInput.into()); }
        Ok(Self::with(host, port, None, options))
    }

    // To one address that the caller chose.
    pub(crate) fn fixed(address: SocketAddr, limit: Duration) -> Self {
        Self::with("", address.port(), Some(address), ClientConnectOptions { limit, ..ClientConnectOptions::default() })
    }

    fn with(host: &str, port: u16, fixed: Option<SocketAddr>, options: ClientConnectOptions) -> Self {
        let ClientConnectOptions { limit, attempt_delay, allow, resolve } = options;
        let names = Arc::new(Names { host: host.to_owned(), resolve, state: Mutex::default() });
        Self { port, limit, attempt_delay, allow, names, fixed, shared: None }
    }

    // Count the lookups together with those of other hosts.
    pub(crate) fn share_lookups(&mut self, count: Arc<AtomicUsize>, most: usize) { self.shared = Some((count, most)); }

    /// Block until a connection is open. `PermissionDenied` means that no address
    /// was allowed, and `TimedOut` that the limit ran out. Nothing was sent.
    pub fn open(&self) -> io::Result<TcpStream> {
        let mut opening = self.start(Instant::now())?;
        loop {
            let now = Instant::now();
            if let Some(socket) = opening.step(self, now)? {
                socket.set_nonblocking(false)?;
                return Ok(socket);
            }
            let wait = opening.wake().map_or(Duration::MAX, |it| it.saturating_duration_since(now));
            let millis = u32::try_from(wait.as_nanos().div_ceil(1_000_000)).unwrap_or(u32::MAX).min(i32::MAX as u32);
            // Only wait here. step takes the events.
            linux::epoll_wait(opening.set.as_raw_fd() as u32, &mut [0u8; 12], 1, millis);
        }
    }

    /// Start to open a connection. Then call `step` until it ends.
    pub(crate) fn start(&self, now: Instant) -> io::Result<Opening> {
        let mut opening = Opening {
            set: own(linux::epoll_create1(CLOEXEC))?, deadline: now.checked_add(self.limit), lookup: None,
            addresses: Vec::new(), next: 0, turn: now, running: Vec::new(), error: None,
        };
        if let Some(address) = self.fixed { opening.addresses.push(address); }
        else if let Ok(address) = self.names.host.parse::<IpAddr>() { opening.addresses.push(SocketAddr::new(address.to_canonical(), self.port)); }
        else {
            let answer = ask(&self.names, self.shared.as_ref())?;
            watch(&opening.set, answer.bell.as_raw_fd(), BELL, EPOLLIN)?;
            opening.lookup = Some(answer);
        }
        Ok(opening)
    }
}

/// A connection on its way. `set` is readable when there is news.
pub(crate) struct Opening {
    pub(crate) set: OwnedFd,
    deadline: Option<Instant>,
    lookup: Option<Arc<Answer>>,
    addresses: Vec<SocketAddr>,
    next: usize,
    // When the next address gets its chance.
    turn: Instant,
    running: Vec<(usize, TcpStream)>,
    error: Option<io::Error>,
}

impl Opening {
    /// When to call `step` although there is no news.
    pub(crate) fn wake(&self) -> Option<Instant> {
        if self.next == self.addresses.len() { return self.deadline; }
        Some(self.deadline.map_or(self.turn, |it| it.min(self.turn)))
    }

    /// Watch only the socket that `step` returned, for the layer above it. The deadline stays.
    pub(crate) fn keep(&mut self, socket: i32, events: u32) -> io::Result<()> {
        self.running.clear();
        self.next = self.addresses.len();
        let entry = event(events, BELL);
        let result = linux::epoll_ctl_mod(self.set.as_raw_fd() as u32, EPOLL_CTL_MOD, socket as u32, Some(&entry));
        if result < 0 { Err(os_error(result)) } else { Ok(()) }
    }

    /// Go on without waiting. The socket it returns does not block.
    pub(crate) fn step(&mut self, target: &ClientConnect, now: Instant) -> io::Result<Option<TcpStream>> {
        if self.deadline.is_some_and(|it| now >= it) { return Err(io::ErrorKind::TimedOut.into()); }
        if let Some(answer) = &self.lookup {
            let Some(found) = answer.found.lock().unwrap().take() else { return Ok(None); };
            self.lookup = None;
            self.addresses = order(&found?).into_iter().map(|it| SocketAddr::new(it, target.port)).collect();
            if self.addresses.is_empty() { return Err(io::ErrorKind::NotFound.into()); }
            self.turn = now;
        }
        loop {
            if let Some(socket) = self.ended(now) { return Ok(Some(socket)); }
            // Start one if nothing runs, or the last one had its time alone.
            if self.next < self.addresses.len() && (self.running.is_empty() || now >= self.turn) {
                let address = self.addresses[self.next];
                self.next += 1;
                // The answer is for this very address, so a name cannot change under it.
                if target.allow.as_ref().is_some_and(|allow| !allow(address.ip())) { continue; }
                let opened = dial(address).and_then(|socket| {
                    watch(&self.set, socket.as_raw_fd(), self.next as u64, EPOLLOUT)?;
                    Ok(socket)
                });
                match opened {
                    Ok(socket) => { self.running.push((self.next, socket)); self.turn = now + target.attempt_delay; }
                    // The first failure is the one to report.
                    Err(failure) => { self.error.get_or_insert(failure); }
                }
                continue;
            }
            if !self.running.is_empty() { return Ok(None); }
            return Err(self.error.take().unwrap_or(io::ErrorKind::PermissionDenied.into()));
        }
    }

    fn ended(&mut self, now: Instant) -> Option<TcpStream> {
        let mut entry = [0u8; 12];
        while linux::epoll_wait(self.set.as_raw_fd() as u32, &mut entry, 1, 0) == 1 {
            let [_, _, _, _, a, b, c, d, e, f, g, h] = entry;
            let id = u64::from_le_bytes([a, b, c, d, e, f, g, h]);
            let index = self.running.iter().position(|(it, _)| *it as u64 == id)?;
            // A socket that failed leaves the set when it closes here.
            let (_, socket) = self.running.remove(index);
            match socket.take_error() {
                Ok(None) => return Some(socket),
                Ok(Some(failure)) | Err(failure) => { self.error.get_or_insert(failure); }
            }
            // Do not let the next address wait for the delay.
            self.turn = now;
        }
        None
    }
}

// RFC 8305 §4. Keep the resolver's order, and alternate the families from the
// first one on.
fn order(found: &[IpAddr]) -> Vec<IpAddr> {
    let mut result: Vec<IpAddr> = Vec::new();
    let all: Vec<IpAddr> = found.iter().map(IpAddr::to_canonical).collect();
    let Some(first) = all.first().map(IpAddr::is_ipv4) else { return result; };
    let mut same = all.iter().filter(|it| it.is_ipv4() == first);
    let mut other = all.iter().filter(|it| it.is_ipv4() != first);
    loop {
        let pair = [same.next(), other.next()];
        if pair == [None, None] { return result; }
        for &address in pair.into_iter().flatten() {
            if !result.contains(&address) { result.push(address); }
            if result.len() == MAX_ADDRESSES { return result; }
        }
    }
}

/// Whether an address belongs to the public internet. False for loopback,
/// private, link-local, shared, documentation, multicast and reserved addresses,
/// and for IPv6 ranges that carry an IPv4 address.
pub fn public_address(address: IpAddr) -> bool {
    match address.to_canonical() {
        IpAddr::V4(it) => public_v4(it),
        IpAddr::V6(it) => public_v6(it),
    }
}

fn public_v4(address: Ipv4Addr) -> bool {
    !matches!(address.octets(),
        [0 | 10 | 127 | 224..=255, ..] | [100, 64..=127, ..] | [169, 254, ..] | [172, 16..=31, ..]
        | [192, 0, 0 | 2, _] | [192, 88, 99, _] | [192, 168, ..] | [198, 18 | 19, ..] | [198, 51, 100, _] | [203, 0, 113, _])
}

// Only 2000::/3 is given out. Inside it, leave out 2001::/23, 2001:db8::/32,
// 2002::/16 and 3fff::/20.
fn public_v6(address: Ipv6Addr) -> bool {
    let [a, b, ..] = address.segments();
    a & 0xE000 == 0x2000 && !matches!((a, b), (0x2001, 0..=0x01FF | 0x0DB8) | (0x2002, _) | (0x3FFF, 0..=0x0FFF))
}
