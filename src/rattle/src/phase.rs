//! Bound the lifetime of each read phase and the connections of one address.
//! The connection owns read-ahead, including any bytes for a successor.
use std::io::{self, BufRead, BufReader, Read};
use std::net::{IpAddr, Ipv6Addr, TcpStream};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

pub const DEFAULT_WORKERS: usize = 8;
pub const DEFAULT_CONNECTIONS: usize = 512;
pub const DRAIN_MILLIS: u64 = 100;
const DRAIN_BYTES: usize = 8192;
pub const MAX_REQUESTS: usize = 1000;
// From here on a connection makes room even with its next request here (#350).
pub const FAIR_REQUESTS: usize = 100;
pub const ACCEPT_BACKOFF_MS: u64 = 100;
pub const HEADER_SECONDS: u64 = 10;
pub const BODY_SECONDS: u64 = 30;
// A request body earns one more second for each of these content bytes
// received (#101, spec/TEARDOWN.md).
pub const BODY_RATE_BYTES: u64 = 64 * 1024;
// How long a connection must wait for its next request before a full
// listener may close it for a waiting client. See spec/CONNECTIONS.md.
pub const IDLE_MILLIS: u64 = 100;
// A connection whose next request takes longer than this gives its worker
// back (#270). Until then the worker waits on the warm connection. This is a
// wait strategy, independent of the configured header deadline.
pub(super) const PROMPT_NANOS: u64 = 100_000_000;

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

/// How to take bytes from the reader: into its buffer, or past it.
pub(super) type Input<'a, T> = &'a mut dyn FnMut(&mut BufReader<T>) -> io::Result<usize>;

pub struct Phase<'a, T = TcpStream> {
    pub(super) reader: &'a mut BufReader<T>,
    pub(super) budget: Budget,
    pub timed_out: bool,
    // A first CR or invalid byte counts even if the line decoder never
    // appends anything. An idle EOF, reset or timer does not start a request.
    pub(super) saw_byte: bool,
    pub(super) expired: bool,
    pub(super) patience: u64,
    // Bytes are known to be there, so the next read needs no new timeout.
    // The first read of a phase sets one, unless it has that value already.
    pub(super) ready: bool,
    // The timeout the transport has now, or 0 if this phase does not know.
    pub(super) armed: u64,
    // The framing parser returns Option. Preserve a transport failure
    // separately so a reset cannot become a syntactic rejection.
    pub(super) read_error: Option<io::ErrorKind>,
    // The last read found the end of the stream.
    pub(super) ended: bool,
    // Only listener-owned request bodies have a grace period.
    pub(super) cancellation: Option<&'a std::sync::atomic::AtomicBool>,
}

impl<'a, T: TimedRead> Phase<'a, T> {
    pub(super) fn transport(&self) -> &T { self.reader.get_ref() }

    pub fn new(reader: &'a mut BufReader<T>, timeout: Duration) -> Self {
        // ServerOptions rejects budgets that cannot fit the contract's input.
        Self { reader, budget: Budget::start(timeout), timed_out: false, saw_byte: false, expired: false, patience: u64::MAX, ready: false, armed: 0, read_error: None, ended: false, cancellation: None }
    }

    /// #101. Move the deadline of a body that has earned time. Call only
    /// for bytes that fill_buf has just returned: it refuses bytes that
    /// arrive at or after the deadline.
    pub(super) fn extend(&mut self, seconds: u64) { self.budget.extend(seconds); }
}

#[derive(Clone)]
pub(super) struct Budget {
    start: Instant,
    pub(super) limit: u64,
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
        if !self.at_hand() { self.through_pauses(&mut |reader| reader.fill_buf().map(|data| data.len()))?; }
        Ok(self.reader.buffer())
    }
}

impl<T: TimedRead> Phase<'_, T> {
    /// Whether bytes are here that arrived in time. They wait for nothing, so
    /// the parser takes them without another look at the clock. Bytes of a
    /// read that came too late are in the buffer as well, and stay refused.
    pub(super) fn at_hand(&mut self) -> bool {
        let here = !self.expired && !self.reader.buffer().is_empty();
        self.saw_byte |= here;
        here
    }

    /// One read, also when the process is stopped and goes on. Linux ends a
    /// read with a timeout then (signal(7)), and nobody has failed. The next
    /// try has the time that is left. Only a read that began can be tried
    /// again, so `armed` tells it from a timeout that could not be set.
    #[inline(always)]
    pub(super) fn through_pauses(&mut self, read: Input<'_, T>) -> io::Result<usize> {
        loop {
            match self.input(read) {
                Err(error) if error.kind() == io::ErrorKind::Interrupted && self.armed != 0 => self.read_error = None,
                // #460, spec/TEARDOWN.md. Sample after the transport has
                // returned, before either a direct read or a buffered refill
                // can publish content or trailers. A stop alone permits both.
                Ok(_) if self.cancellation.is_some_and(|flag| flag.load(ORDER)) => {
                    self.read_error = Some(io::ErrorKind::ConnectionAborted);
                    return Err(io::ErrorKind::ConnectionAborted.into());
                }
                result => return result,
            }
        }
    }

    /// One read under this phase's deadline. Returns the bytes at hand.
    /// verification/refill.py reads its compiled form. Call `through_pauses`.
    fn input(&mut self, read: Input<'_, T>) -> io::Result<usize> {
        // RFC 9112 §9.5 leaves duration and policy local. A fresh timeout
        // per refill lets a slow peer renew the budget indefinitely.
        // CVE-2018-12122, evidence/CASES.md and lean/PhaseClock.lean.
        let left = self.budget.remaining();
        if left == 0 {
            self.expired = true;
            self.timed_out = true;
            return Err(io::ErrorKind::TimedOut.into());
        }
        let known = std::mem::take(&mut self.ready) && self.armed != 0;
        if self.reader.buffer().is_empty() && !known {
            let wait = left.min(self.patience);
            if self.armed != wait {
                self.armed = 0;
                if let Err(error) = self.reader.get_ref().read_timeout(Duration::from_nanos(wait)) {
                    self.read_error = Some(error.kind());
                    return Err(error);
                }
                self.armed = wait;
            }
        }
        let result = read(self.reader);
        if let Ok(count) = &result { self.saw_byte |= *count != 0; self.ended = *count == 0; }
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
            Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
    }
}

// Named in full because a test harness adds its own import of Ordering.
pub(super) const ORDER: std::sync::atomic::Ordering = std::sync::atomic::Ordering::SeqCst;
// Local listener admission policy (#112, spec/CONNECTIONS.md). The peer
// comes from accept, before waiting for a head or evicting an idle client.
// A key lives only while the listener holds a connection for it.
pub(super) struct AddressLimit {
    limit: usize,
    counts: Mutex<std::collections::HashMap<IpAddr, usize>>,
}

pub(super) struct AddressLease {
    owner: Arc<AddressLimit>,
    key: IpAddr,
}

impl AddressLimit {
    pub(super) fn new(limit: usize) -> Self {
        Self { limit, counts: Mutex::new(std::collections::HashMap::new()) }
    }

    fn reserve(this: &Arc<Self>, ip: IpAddr) -> Option<AddressLease> {
        if this.limit == 0 { return Some(AddressLease { owner: this.clone(), key: ip }); }
        // Canonicalize mapped IPv4 before grouping native IPv6 by /64.
        let key = match ip.to_canonical() {
            IpAddr::V6(v6) => IpAddr::V6(Ipv6Addr::from_bits(v6.to_bits() & (u128::MAX << 64))),
            v4 => v4,
        };
        let mut counts = this.counts.lock().unwrap();
        let count = counts.entry(key).or_insert(0);
        if *count >= this.limit { return None; }
        *count += 1;
        Some(AddressLease { owner: this.clone(), key })
    }

    pub(super) fn admit(this: &Arc<Self>, ip: IpAddr, mut peer: &TcpStream) -> Option<AddressLease> {
        if let Some(lease) = Self::reserve(this, ip) { return Some(lease); }
        // Match nginx's default limit_conn status. One nonblocking attempt,
        // outside the accounting lock. Never wait for the peer to read.
        if peer.set_nonblocking(true).is_ok() {
            let _ = std::io::Write::write(&mut peer,
                b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
        }
        None
    }
}

impl Drop for AddressLease {
    fn drop(&mut self) {
        if self.owner.limit == 0 { return; }
        let mut counts = self.owner.counts.lock().unwrap();
        let count = counts.get_mut(&self.key).unwrap();
        *count -= 1;
        if *count == 0 { counts.remove(&self.key); }
    }
}

pub(crate) fn start_workers<T>(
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

// Bytes that arrived in time are the parser's, however long it takes to ask
// for them. Bytes of a late read stay refused, though the buffer has them.
#[cfg(test)]
#[test]
fn only_bytes_that_came_in_time_are_at_hand() {
    struct Slow { delay: Duration, reads: usize }
    impl Read for Slow {
        fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
            std::thread::sleep(self.delay);
            self.reads += 1;
            dst[..4].copy_from_slice(b"GET ");
            Ok(4)
        }
    }
    impl TimedRead for Slow { fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) } }
    let limit = Duration::from_millis(200);

    let mut late = BufReader::new(Slow { delay: limit * 2, reads: 0 });
    let mut phase = Phase::new(&mut late, limit);
    for _ in 0..3 { assert_eq!(phase.fill_buf().unwrap_err().kind(), io::ErrorKind::TimedOut); }
    assert!(phase.timed_out && phase.expired);
    assert_eq!(late.buffer(), b"GET ");
    assert_eq!(late.get_ref().reads, 1);

    let mut prompt = BufReader::new(Slow { delay: Duration::ZERO, reads: 0 });
    let mut phase = Phase::new(&mut prompt, limit);
    assert_eq!(phase.fill_buf().unwrap(), b"GET ");
    phase.consume(1);
    std::thread::sleep(limit * 2);
    assert_eq!(phase.fill_buf().unwrap(), b"ET ");
    assert!(!phase.timed_out);
    phase.consume(3);
    assert_eq!(phase.fill_buf().unwrap_err().kind(), io::ErrorKind::TimedOut);
    assert_eq!(prompt.get_ref().reads, 1);
    // A new phase begins with what the last one left, and that is a byte.
    let mut next = BufReader::new(Slow { delay: Duration::ZERO, reads: 0 });
    next.fill_buf().unwrap();
    let mut phase = Phase::new(&mut next, limit);
    phase.fill_buf().unwrap();
    assert!(phase.saw_byte);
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
    let limits = Arc::new(AddressLimit::new(1));
    let ipv4 = "192.0.2.1".parse().unwrap();
    let mapped = "::ffff:192.0.2.1".parse().unwrap();
    let native = "2001:db8:1:2::1".parse().unwrap();
    let same_prefix = "2001:db8:1:2:ffff::2".parse().unwrap();
    let other_prefix = "2001:db8:1:3::1".parse().unwrap();
    {
        let one = AddressLimit::reserve(&limits, ipv4).unwrap();
        assert!(AddressLimit::reserve(&limits, mapped).is_none());
        let _two = AddressLimit::reserve(&limits, native).unwrap();
        assert!(AddressLimit::reserve(&limits, same_prefix).is_none());
        let _three = AddressLimit::reserve(&limits, other_prefix).unwrap();
        drop(one);
        let _replacement = AddressLimit::reserve(&limits, mapped).unwrap();
        assert!(AddressLimit::reserve(&limits, ipv4).is_none());
    }
    assert!(limits.counts.lock().unwrap().is_empty());
    let disabled = Arc::new(AddressLimit::new(0));
    let _a = AddressLimit::reserve(&disabled, ipv4).unwrap();
    let _b = AddressLimit::reserve(&disabled, ipv4).unwrap();
    assert!(disabled.counts.lock().unwrap().is_empty());
}

#[cfg(test)]
#[test]
fn address_limit_admits_only_the_configured_number() {
    let limits = Arc::new(AddressLimit::new(2));
    let attempted = std::sync::Barrier::new(8);
    let ip = "127.0.0.1".parse().unwrap();
    std::thread::scope(|scope| {
        let mut threads = Vec::new();
        for _ in 0..8 {
            threads.push(scope.spawn(|| {
                let lease = AddressLimit::reserve(&limits, ip);
                attempted.wait();
                lease.is_some()
            }));
        }
        let admitted = threads.into_iter().map(|t| usize::from(t.join().unwrap())).sum::<usize>();
        assert_eq!(admitted, 2);
    });
    assert!(limits.counts.lock().unwrap().is_empty());
}
