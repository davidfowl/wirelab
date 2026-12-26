//! Bound simultaneous connection owners and the lifetime of each read phase.
//! The connection owns read-ahead, including any bytes for a successor.
use std::io::{self, BufRead, BufReader, Read};
use std::net::{IpAddr, Ipv6Addr, TcpListener, TcpStream};
use std::sync::atomic::AtomicU64;
use std::sync::{Condvar, Mutex};
use std::time::{Duration, Instant};

pub const DEFAULT_WORKERS: usize = 8;
pub const DRAIN_MILLIS: u64 = 100;
const DRAIN_BYTES: usize = 8192;
pub const MAX_REQUESTS: usize = 100;
pub const ACCEPT_BACKOFF_MS: u64 = 100;
pub const HEADER_SECONDS: u64 = 10;
pub const BODY_SECONDS: u64 = 30;
// A request body earns one more second for each of these content bytes
// received (#101, spec/TEARDOWN.md).
pub const BODY_RATE_BYTES: u64 = 64 * 1024;
// How long a connection must wait for its next request before a full
// listener may close it for a waiting client. See spec/CONNECTIONS.md.
pub const IDLE_MILLIS: u64 = 100;

// #131. Bound the first blocking receive to avoid a long socket timer.
// This is a wait strategy, independent of the configured header deadline.
const PROMPT_NANOS: u64 = 100_000_000;

#[cfg(not(feature = "contracts"))]
mod clock {
    pub fn remaining(limit: u64, elapsed: u64) -> u64 {
        limit.saturating_sub(elapsed)
    }
}

/// Set the maximum wait for the next blocking read. The phase rechecks
/// its monotonic deadline before handing the bytes to the parser.
pub trait TimedRead: Read {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()>;
}

impl TimedRead for TcpStream {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> {
        self.set_read_timeout(Some(timeout))
    }
}

// Only the TCP listener owns idle slots. Hosted transports supply their
// own wait policy. Neither path waits on the socket for buffered bytes.
pub(super) type Idle<'a, T> = (&'a Slot<'a>, &'a dyn Fn(&T, Duration) -> io::Result<bool>);

pub struct Phase<'a, T = TcpStream> {
    reader: &'a mut BufReader<T>,
    budget: Budget,
    pub timed_out: bool,
    // A first CR or invalid byte counts even if the line decoder never
    // appends anything. An idle EOF, reset or timer does not start a request.
    pub(super) saw_byte: bool,
    pub(super) expired: bool,
    probing: bool,
    // The framing parser returns Option. Preserve a transport failure
    // separately so a reset cannot become a syntactic rejection.
    pub(super) read_error: Option<io::ErrorKind>,
}

impl<'a, T: TimedRead> Phase<'a, T> {
    pub(super) fn transport(&self) -> &T { self.reader.get_ref() }

    pub fn new(reader: &'a mut BufReader<T>, timeout: Duration) -> Self {
        // ServerOptions rejects budgets that cannot fit the contract's input.
        Self { reader, budget: Budget::start(timeout), timed_out: false, saw_byte: false, expired: false, probing: false, read_error: None }
    }

    /// #101. Move the deadline of a body that has earned time. Call only
    /// for bytes that fill_buf has just returned: it refuses bytes that
    /// arrive at or after the deadline.
    pub(super) fn extend(&mut self, seconds: u64) { self.budget.extend(seconds); }

    /// Only the wait for a request's first byte counts as idle. BufReader
    /// retains bytes, but neither EOF nor an error. Pass both back to the
    /// session instead of reading the transport again (#100, RFC 9112 §9.6).
    pub(super) fn first_byte(&mut self, (slot, ready): Idle<'_, T>) -> io::Result<bool> {
        if !self.reader.buffer().is_empty() { return Ok(true); }
        slot.wait();
        // Prompt keepalive requests need only the usual timed read. A
        // silent peer pays for one short wake, then poll spends the balance.
        // Short budgets go directly to poll to avoid socket timer rounding.
        self.probing = self.budget.limit > PROMPT_NANOS;
        let first = loop {
            if !self.probing {
                let Ok(left) = self.budget.wait() else {
                    self.expired = true;
                    self.timed_out = true;
                    break Err(io::ErrorKind::TimedOut.into());
                };
                match ready(self.reader.get_ref(), left) {
                    Ok(true) => {}
                    Ok(false) => continue,
                    Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                    Err(error) => {
                        self.read_error = Some(error.kind());
                        break Err(error);
                    }
                }
            }
            let error = match self.fill_buf() {
                Ok(data) => break Ok(!data.is_empty()),
                Err(error) => error,
            };
            // Linux reports SO_RCVTIMEO expiry as EAGAIN. An error
            // arming the timeout never sets timed_out. A late return
            // from fill_buf is TimedOut, never a retry.
            let retry = self.probing && self.timed_out && error.kind() == io::ErrorKind::WouldBlock;
            if !retry && error.kind() != io::ErrorKind::Interrupted {
                break Err(error);
            }
            self.probing = false;
            self.timed_out = false;
            self.read_error = None;
        };
        self.probing = false;
        slot.resume();
        first
    }
}

#[derive(Clone)]
pub(super) struct Budget {
    start: Instant,
    limit: u64,
}

impl<T> Phase<'_, T> {
    // spec/DUPLEX-RESPONSE.md. A duplex reply writes between reads of the
    // same upload. The reader never buffers output.
    pub(super) fn socket(&mut self) -> &mut T { self.reader.get_mut() }

    // Both directions stop at the earlier of this phase's deadline and a
    // write deadline starting now. Returns that deadline and whether the
    // write deadline was the earlier one.
    pub(super) fn share_deadline(&mut self, write: Duration) -> (Budget, bool) {
        let write = Budget::start(write);
        let earlier = write.remaining() < self.budget.remaining();
        if earlier { self.budget = write; }
        (self.budget.clone(), earlier)
    }
}

impl Budget {
    pub(super) fn start(timeout: Duration) -> Self {
        Self { start: Instant::now(), limit: u64::try_from(timeout.as_nanos()).unwrap_or(0) }
    }

    fn extend(&mut self, seconds: u64) {
        self.limit = self.limit.saturating_add(seconds.saturating_mul(1_000_000_000));
    }

    pub(super) fn wait(&self) -> io::Result<Duration> {
        let nanos = self.remaining();
        if nanos == 0 { return Err(io::ErrorKind::TimedOut.into()); }
        Ok(Duration::from_nanos(nanos))
    }

    pub(super) fn remaining(&self) -> u64 {
        // A gap beyond u64 nanoseconds has exhausted every valid budget.
        let elapsed = u64::try_from(self.start.elapsed().as_nanos()).unwrap_or(u64::MAX);
        clock::remaining(self.limit, elapsed)
    }
}

impl<T: TimedRead> Read for Phase<'_, T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if dst.is_empty() { return Ok(0); }
        let data = self.fill_buf()?;
        let n = data.len().min(dst.len());
        dst[..n].copy_from_slice(&data[..n]);
        self.consume(n);
        Ok(n)
    }
}

impl<T: TimedRead> BufRead for Phase<'_, T> {
    fn consume(&mut self, count: usize) { self.reader.consume(count); }

    fn fill_buf(&mut self) -> io::Result<&[u8]> {
        // RFC 9112 §9.5 leaves duration and policy local. A fresh timeout
        // per refill lets a slow peer renew the budget indefinitely.
        // CVE-2018-12122, evidence/CASES.md and lean/PhaseClock.lean.
        let left = self.budget.remaining();
        if left == 0 {
            self.expired = true;
            self.timed_out = true;
            return Err(io::ErrorKind::TimedOut.into());
        }
        if self.reader.buffer().is_empty() {
            let wait = if self.probing { left.min(PROMPT_NANOS) } else { left };
            if let Err(error) = self.reader.get_ref().read_timeout(Duration::from_nanos(wait)) {
                self.read_error = Some(error.kind());
                return Err(error);
            }
        }
        let result = self.reader.fill_buf();
        if let Ok(data) = &result { self.saw_byte |= !data.is_empty(); }
        // The OS can round socket timeouts up. A successful late refill
        // must not release bytes to the parser, even at exact equality.
        if self.budget.remaining() == 0 {
            self.expired = true;
            self.timed_out = true;
            return Err(io::ErrorKind::TimedOut.into());
        }
        if let Err(e) = &result {
            self.read_error = Some(e.kind());
            self.timed_out = matches!(e.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock);
        }
        result
    }
}

// RFC 9112 §9.6. Discard late input after FIN so a reset does not
// obscure the final reply. Never dispatch a buffered successor. One
// absolute budget bounds the wait for a peer that keeps writing. A limit
// on bytes would lose the reply to a client that is still uploading (#51).
// See spec/TEARDOWN.md and lean/Teardown.lean for the default bounds.
pub fn finish_output(socket: &mut TcpStream, budget: Duration) {
    if socket.shutdown(std::net::Shutdown::Write).is_err() { return; }
    let start = Instant::now();
    let mut discard = [0u8; DRAIN_BYTES];
    loop {
        let left = budget.saturating_sub(start.elapsed());
        if left.is_zero() || socket.set_read_timeout(Some(left)).is_err() { break; }
        match socket.read(&mut discard) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
    }
}

// Named in full because a test harness adds its own import of Ordering.
const ORDER: std::sync::atomic::Ordering = std::sync::atomic::Ordering::SeqCst;
const BUSY: u64 = 0;
const GIVEN_UP: u64 = u64::MAX;

/// Every worker accepts for itself, and there is one more worker than slots.
/// A worker that accepts a client while every slot is taken holds it, closes
/// the connection that has waited longest for its next request, and serves
/// the client once a slot is free. Only one worker can be holding a client,
/// so two connections never close for the same one.
///
/// The extra worker stays out of accept until the listener is full and a
/// connection has been idle long enough to close. A worker waiting in accept
/// takes the next client on a cold thread, which cost 9% of throughput when
/// clients reconnected every 100 requests.
pub(super) struct Door {
    opened: Instant,
    limit: usize,
    taken: AtomicU64,
    // Set while a worker holds a client without a slot.
    holding: AtomicU64,
    // When each worker began waiting for a request, or BUSY or GIVEN_UP.
    since: Vec<AtomicU64>,
    turn: Mutex<()>,
    changed: Condvar,
}

pub struct Slot<'a> {
    door: &'a Door,
    index: usize,
}

impl Slot<'_> {
    fn wait(&self) {
        let now = self.door.now();
        self.door.since[self.index].store(now, ORDER);
    }

    // A connection chosen for closing stays chosen, even if bytes arrived
    // at the same moment. Its request is served and the next read ends it.
    fn resume(&self) {
        let mark = &self.door.since[self.index];
        let seen = mark.load(ORDER);
        if seen != GIVEN_UP {
            let _ = mark.compare_exchange(seen, BUSY, ORDER, ORDER);
        }
    }
}

impl Door {
    pub(super) fn new(slots: usize) -> Self {
        let mut since = Vec::with_capacity(slots + 1);
        for _ in 0..slots + 1 { since.push(AtomicU64::new(BUSY)); }
        Self {
            opened: Instant::now(), limit: slots, taken: AtomicU64::new(0), holding: AtomicU64::new(0),
            since, turn: Mutex::new(()), changed: Condvar::new(),
        }
    }

    pub(super) fn slot(&self, index: usize) -> Slot<'_> { Slot { door: self, index } }

    fn now(&self) -> u64 {
        // Never BUSY or GIVEN_UP.
        u64::try_from(self.opened.elapsed().as_nanos()).unwrap_or(GIVEN_UP - 1).clamp(1, GIVEN_UP - 1)
    }

    fn take(&self) -> bool {
        let limit = self.limit as u64;
        self.taken.fetch_update(ORDER, ORDER, |n| if n < limit { Some(n + 1) } else { None }).is_ok()
    }

    /// Whether this worker may accept now. Only the extra worker waits.
    /// Returns false if `stopped` came first.
    pub(super) fn ready(&self, index: usize, stopped: &impl Fn() -> bool) -> bool {
        if index < self.limit { return !stopped(); }
        let mut turn = self.turn.lock().unwrap();
        loop {
            if stopped() { return false; }
            if self.crowded() { return true; }
            turn = self.changed.wait_timeout(turn, Duration::from_millis(IDLE_MILLIS)).unwrap().0;
        }
    }

    // A supervisor-owned listener may have been readable for a while.
    // The eligible idle peer can have resumed in the meantime (#55, #82).
    pub(super) fn may_accept(&self) -> bool {
        self.taken.load(ORDER) < self.limit as u64 || self.crowded()
    }

    fn crowded(&self) -> bool {
        if self.taken.load(ORDER) < self.limit as u64 { return false; }
        let now = self.now();
        self.since.iter().any(|mark| {
            let since = mark.load(ORDER);
            since != BUSY && since != GIVEN_UP && now.saturating_sub(since) >= IDLE_MILLIS * 1_000_000
        })
    }

    /// Take a slot for a client this worker has accepted. Returns false if
    /// `stopped` came first. `kick` runs `choose` and, if it agrees, shuts
    /// down reading on that worker's connection. It must do both under the
    /// lock the worker holds to call `clear`, so it cannot reach a newer
    /// connection.
    pub(super) fn enter(&self, kick: &impl Fn(usize, &dyn Fn() -> bool), stopped: &impl Fn() -> bool) -> bool {
        if self.take() { return true; }
        let mut turn = self.turn.lock().unwrap();
        self.holding.store(1, ORDER);
        let entered = loop {
            if self.take() { break true; }
            if stopped() { break false; }
            let pause = self.make_room(kick);
            turn = self.changed.wait_timeout(turn, pause).unwrap().0;
        };
        self.holding.store(0, ORDER);
        entered
    }

    /// The worker's connection is gone. Call under the lock `kick` uses.
    pub(super) fn clear(&self, index: usize) {
        self.since[index].store(BUSY, ORDER);
    }

    /// Give the slot back, after `clear`.
    pub(super) fn leave(&self) {
        self.taken.fetch_sub(1, ORDER);
        if self.holding.load(ORDER) != 0 { self.wake(); }
    }

    pub(super) fn wake(&self) {
        let _turn = self.turn.lock().unwrap();
        self.changed.notify_all();
    }

    // Returns how long to wait before looking again.
    fn make_room(&self, kick: &impl Fn(usize, &dyn Fn() -> bool)) -> Duration {
        let idle = Duration::from_millis(IDLE_MILLIS);
        let mut longest: Option<(usize, u64)> = None;
        for (index, mark) in self.since.iter().enumerate() {
            let since = mark.load(ORDER);
            // The connection already chosen for this client is still closing.
            if since == GIVEN_UP { return idle; }
            if since != BUSY && longest.is_none_or(|(_, least)| since < least) {
                longest = Some((index, since));
            }
        }
        let Some((index, since)) = longest else { return idle; };
        let waited = Duration::from_nanos(self.now().saturating_sub(since));
        if waited < idle { return idle - waited; }
        kick(index, &|| self.since[index].compare_exchange(since, GIVEN_UP, ORDER, ORDER).is_ok());
        // If its request arrived first the mark has changed. Look again soon.
        if self.since[index].load(ORDER) == GIVEN_UP { idle } else { Duration::from_nanos(1) }
    }
}

// Local listener admission policy (#112, spec/CONNECTIONS.md). The peer
// comes from accept, before waiting for a head or evicting an idle client.
// A key lives only while at least one worker holds a connection for it.
pub(super) struct AddressLimit {
    limit: usize,
    counts: Mutex<std::collections::HashMap<IpAddr, usize>>,
}

pub(super) struct AddressLease<'a> {
    owner: &'a AddressLimit,
    key: IpAddr,
}

impl AddressLimit {
    pub(super) fn new(limit: usize) -> Self {
        Self { limit, counts: Mutex::new(std::collections::HashMap::new()) }
    }

    fn reserve(&self, ip: IpAddr) -> Option<AddressLease<'_>> {
        if self.limit == 0 { return Some(AddressLease { owner: self, key: ip }); }
        // Canonicalize mapped IPv4 before grouping native IPv6 by /64.
        let key = match ip.to_canonical() {
            IpAddr::V6(v6) => IpAddr::V6(Ipv6Addr::from_bits(v6.to_bits() & (u128::MAX << 64))),
            v4 => v4,
        };
        let mut counts = self.counts.lock().unwrap();
        let count = counts.entry(key).or_insert(0);
        if *count >= self.limit { return None; }
        *count += 1;
        Some(AddressLease { owner: self, key })
    }

    pub(super) fn admit(&self, ip: IpAddr, mut peer: &TcpStream) -> Option<AddressLease<'_>> {
        if let Some(lease) = self.reserve(ip) { return Some(lease); }
        // Match nginx's default limit_conn status. One nonblocking attempt,
        // outside the accounting lock. Never wait for the peer to read.
        if peer.set_nonblocking(true).is_ok() {
            let _ = std::io::Write::write(&mut peer,
                b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
        }
        None
    }
}

impl Drop for AddressLease<'_> {
    fn drop(&mut self) {
        if self.owner.limit == 0 { return; }
        let mut counts = self.owner.counts.lock().unwrap();
        let count = counts.get_mut(&self.key).unwrap();
        *count -= 1;
        if *count == 0 { counts.remove(&self.key); }
    }
}

// RFC 9112 §9.3.2 orders replies on one connection. An idle keep-alive
// occupies a single slot. At capacity one worker holds a new peer and the
// listener queues the rest.
// Scope the workers so the handler can borrow synchronized state.
pub fn serve(
    listener: &TcpListener,
    slots: usize,
    addresses: &AddressLimit,
    retry_delay: Duration,
    handler: impl Fn(TcpStream, &Slot<'_>) -> Option<()> + Sync,
) -> io::Result<()> {
    let door = Door::new(slots);
    // A second descriptor per connection lets another worker end a blocked read.
    let mut none = Vec::with_capacity(slots + 1);
    for _ in 0..slots + 1 { none.push(None); }
    let peers: Mutex<Vec<Option<TcpStream>>> = Mutex::new(none);
    let kick = |index: usize, choose: &dyn Fn() -> bool| {
        let peers = peers.lock().unwrap();
        if choose() {
            if let Some(peer) = &peers[index] { let _ = peer.shutdown(std::net::Shutdown::Read); }
        }
    };
    let run = |index: usize| while door.ready(index, &|| false) {
        match listener.accept() {
            Ok((socket, peer)) => {
                let Some(lease) = addresses.admit(peer.ip(), &socket) else { continue; };
                if !door.enter(&kick, &|| false) { continue; }
                // Without the second descriptor the connection is still
                // served. It cannot be closed early for another client.
                peers.lock().unwrap()[index] = socket.try_clone().ok();
                let _ = handler(socket, &door.slot(index));
                {
                    let mut peers = peers.lock().unwrap();
                    peers[index] = None;
                    door.clear(index);
                }
                drop(lease);
                door.leave();
            }
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => std::thread::sleep(retry_delay),
        }
    };
    // One worker more than slots. The caller is the extra one. The
    // graceful listener instead uses its caller to monitor shutdown.
    start_workers(slots, || Ok(std::thread::Builder::new()), run, || run(slots))
}

pub(super) fn start_workers<T>(
    children: usize,
    mut builder: impl FnMut() -> io::Result<std::thread::Builder>,
    run: impl Fn(usize) + Sync,
    on_ready: impl FnOnce() -> T,
) -> io::Result<T> {
    // Hold the gate while creating the whole pool. On launch failure
    // the guard must unlock with false *before* we join earlier children.
    let ready = std::sync::Mutex::new(false);
    std::thread::scope(|scope| {
        let mut handles = Vec::with_capacity(children);
        let gate = &ready;
        let run = &run;
        let launch = (|| {
            let mut started = ready.lock().unwrap();
            for index in 0..children {
                handles.push(builder()?.spawn_scoped(scope, move || {
                    let admitted = *gate.lock().unwrap();
                    if admitted { run(index); }
                })?);
            }
            *started = true;
            Ok(())
        })();
        let result = launch.map(|()| on_ready());
        // A scope can observe callback completion before the native
        // thread finishes teardown. Join each handle before returning.
        for handle in handles { handle.join().unwrap(); }
        result
    })
}

#[cfg(test)]
#[test]
fn worker_startup_is_atomic() {
    use std::sync::atomic::{AtomicUsize, Ordering};
    let calls = AtomicUsize::new(0);
    let run = || {
        calls.fetch_add(1, Ordering::Relaxed);
    };
    let mut attempts = 0;
    let error = start_workers(2, || {
        attempts += 1;
        if attempts == 2 { return Err(io::Error::other("second worker")); }
        Ok(std::thread::Builder::new())
    }, |_| run(), run).unwrap_err();
    assert_eq!(error.to_string(), "second worker");
    assert_eq!(calls.load(Ordering::Relaxed), 0);
    start_workers(2, || Ok(std::thread::Builder::new()), |_| run(), run).unwrap();
    assert_eq!(calls.load(Ordering::Relaxed), 3);
}

#[cfg(test)]
#[test]
fn address_limit_groups_and_reclaims_keys() {
    let limits = AddressLimit::new(1);
    let ipv4 = "192.0.2.1".parse().unwrap();
    let mapped = "::ffff:192.0.2.1".parse().unwrap();
    let native = "2001:db8:1:2::1".parse().unwrap();
    let same_prefix = "2001:db8:1:2:ffff::2".parse().unwrap();
    let other_prefix = "2001:db8:1:3::1".parse().unwrap();
    {
        let one = limits.reserve(ipv4).unwrap();
        assert!(limits.reserve(mapped).is_none());
        let _two = limits.reserve(native).unwrap();
        assert!(limits.reserve(same_prefix).is_none());
        let _three = limits.reserve(other_prefix).unwrap();
        drop(one);
        let _replacement = limits.reserve(mapped).unwrap();
        assert!(limits.reserve(ipv4).is_none());
    }
    assert!(limits.counts.lock().unwrap().is_empty());
    let disabled = AddressLimit::new(0);
    let _a = disabled.reserve(ipv4).unwrap();
    let _b = disabled.reserve(ipv4).unwrap();
    assert!(disabled.counts.lock().unwrap().is_empty());
}

#[cfg(test)]
#[test]
fn address_limit_admits_only_the_configured_number() {
    let limits = AddressLimit::new(2);
    let attempted = std::sync::Barrier::new(8);
    let ip = "127.0.0.1".parse().unwrap();
    std::thread::scope(|scope| {
        let mut threads = Vec::new();
        for _ in 0..8 {
            threads.push(scope.spawn(|| {
                let lease = limits.reserve(ip);
                attempted.wait();
                lease.is_some()
            }));
        }
        let admitted = threads.into_iter().map(|t| usize::from(t.join().unwrap())).sum::<usize>();
        assert_eq!(admitted, 2);
    });
    assert!(limits.counts.lock().unwrap().is_empty());
}
