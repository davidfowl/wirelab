//! Let a quiet connection wait without a worker (#270, spec/CONNECTIONS.md).
//!
//! One epoll set holds the listener and every connection that waits for a
//! request. Free workers block on that set. A worker owns a connection from
//! its first byte until the reply is finished, and hands it back here when no
//! next request follows. The thread that called serve keeps the time: it
//! closes what has waited too long and makes room when the listener is full.
use super::phase::{finish_output, AddressLease, AddressLimit, Budget, Phase, TimedRead, IDLE_MILLIS, ORDER, PROMPT_NANOS};
use super::shutdown::{poll_read, unread};
use std::cell::Cell;
use std::io::{self, BufRead};
use std::net::{Shutdown, SocketAddr, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::sync::atomic::AtomicU64;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

#[cfg(feature = "contracts")]
use std::os::linux;
#[cfg(not(feature = "contracts"))]
use super::shutdown::linux;

// While last replies make room, a connection must have waited this long
// before it is closed without a word.
const QUIET_MILLIS: u64 = 1000;
// A held client gives finished replies this long to make room first.
const GRACE_MILLIS: u64 = 50;
const MILLI: u64 = 1_000_000;
const NEVER: u64 = u64::MAX;
// Clients accepted before looking at the connections again.
const ACCEPT_BATCH: usize = 64;

// Linux x86-64.
const CLOEXEC: u32 = 0o2_000_000;
const EPOLL_CTL_ADD: u32 = 1;
const EPOLL_CTL_MOD: u32 = 3;
const EPOLLIN: u32 = 1;
const EPOLLRDHUP: u32 = 0x2000;
const EPOLLONESHOT: u32 = 1 << 30;

// What an event refers to. A seat packs its turn above its index.
const LISTENER: u64 = u64::MAX;
const BELL: u64 = u64::MAX - 1;

// Only the TCP listener owns slots. Its transport can say whether input is
// ready. Hosted transports supply their own wait policy.
pub(super) type Idle<'a, T> = (&'a Slot<'a>, &'a dyn Fn(&T) -> bool);

pub(super) type Accepted = io::Result<(TcpStream, SocketAddr)>;

/// The limits of one listener.
#[derive(Clone, Copy)]
pub(super) struct Rules {
    pub(super) connections: usize,
    pub(super) header_timeout: Duration,
    pub(super) drain_timeout: Duration,
    pub(super) retry_delay: Duration,
}

/// A connection and all that must follow it from one worker to the next.
pub(super) struct Guest {
    pub(super) socket: TcpStream,
    // A graceful listener ends a blocked read or write through this one.
    pub(super) second: Option<TcpStream>,
    lease: AddressLease,
    // None until a worker or a seat starts the wait for its first request.
    budget: Option<Budget>,
    used: usize,
    began: u64,
    since: u64,
    // When the keeper acts. NEVER once unread bytes wait for a worker.
    deadline: u64,
    watched: bool,
    closing: bool,
}

// The turn changes whenever a guest leaves the seat, so a late event
// cannot reach the next one.
struct Seat {
    turn: u32,
    guest: Option<Guest>,
}

struct Held {
    socket: TcpStream,
    second: Option<TcpStream>,
    lease: AddressLease,
    since: u64,
}

struct Inside {
    seats: Vec<Seat>,
    vacant: Vec<usize>,
    seated: usize,
    // A client accepted while the listener was full. The rest stay in the
    // accept queue, so clients are served in the order they arrived.
    held: Option<Held>,
    // When to look at the listener again after a failed accept.
    rearm: u64,
    // When the keeper wakes next, and whether somebody has news for it.
    wake: u64,
    news: bool,
    stopping: bool,
}

pub(super) struct Room {
    set: OwnedFd,
    // Always readable, and in the set only once every worker may leave.
    bell: OwnedFd,
    opened: Instant,
    rules: Rules,
    // Workers waiting for an event, connections admitted, clients held.
    free: AtomicU64,
    open: AtomicU64,
    holding: AtomicU64,
    // Who is making room with a last reply, when that last happened, and
    // the last millisecond in which a reply looked for a waiting client.
    claim: AtomicU64,
    moved: AtomicU64,
    probed: AtomicU64,
    inside: Mutex<Inside>,
    changed: Condvar,
}

/// The connection a worker is serving, as its session sees it.
pub struct Slot<'a> {
    room: &'a Room,
    index: usize,
    queue: &'a TcpListener,
    began: u64,
    since: Cell<u64>,
    used: Cell<usize>,
    budget: Cell<Option<Budget>>,
    leaving: Cell<bool>,
}

// One word holds the claim, so nobody can see a new owner with an old time.
// Milliseconds go above the worker's number plus one. Zero is free.
fn claim_word(now: u64, index: usize) -> u64 { now / MILLI * 65536 + index as u64 + 1 }

fn claimed_by(held: u64, index: usize) -> bool { held % 65536 == index as u64 + 1 }

// A peer that never reads its last reply cannot hold the claim for longer.
fn claim_live(held: u64, now: u64) -> bool {
    held != 0 && now / MILLI < held / 65536 + IDLE_MILLIS
}

// How long a silent connection keeps its place while a client waits.
fn patience(moved: u64, now: u64) -> u64 {
    if moved != 0 && now < moved.saturating_add(IDLE_MILLIS * MILLI) { QUIET_MILLIS } else { IDLE_MILLIS }
}

fn nanos(time: Duration) -> u64 { u64::try_from(time.as_nanos()).unwrap_or(NEVER) }

fn own(fd: isize) -> io::Result<OwnedFd> {
    let Ok(fd) = i32::try_from(fd) else { return Err(io::ErrorKind::Other.into()); };
    if fd < 0 { return Err(io::ErrorKind::Other.into()); }
    // SAFETY: the kernel has just returned this descriptor and nobody else
    // knows it.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

fn token(index: usize, turn: u32) -> u64 { u64::from(turn) << 32 | index as u64 }

fn event(events: u32, data: u64) -> [u8; 12] {
    let [a, b, c, d] = events.to_le_bytes();
    let [e, f, g, h, i, j, k, l] = data.to_le_bytes();
    [a, b, c, d, e, f, g, h, i, j, k, l]
}

/// Whether bytes, an end or an error are ready. Never waits.
pub(super) fn readable(socket: &TcpStream) -> bool { !matches!(unread(socket), Ok(false)) }

impl Slot<'_> {
    pub(super) fn used(&self) -> usize { self.used.get() }

    /// Continue the wait that this connection's last worker began. The
    /// deadline does not move. Returns false on a new wait.
    pub(super) fn resume(&self, budget: &mut Budget) -> bool {
        match self.budget.take() {
            Some(earlier) => { *budget = earlier; true }
            None => { self.since.set(self.room.now()); false }
        }
    }

    /// Whether every other worker is busy. Then nobody would notice a
    /// client while this worker waits for its own.
    pub(super) fn alone(&self) -> bool { self.room.free.load(ORDER) == 0 }

    /// Hand the connection back. No byte of a request may have been read.
    pub(super) fn part(&self, budget: &Budget) {
        self.budget.set(Some(budget.clone()));
        self.leaving.set(true);
    }

    /// Whether the wait ended by handing the connection back after `used`
    /// requests.
    pub(super) fn parted(&self, used: usize) -> bool {
        if !self.leaving.get() { return false; }
        self.used.set(used);
        true
    }

    pub(super) fn parting(&self) -> bool { self.leaving.get() }

    /// RFC 9112 §9.6. A reply can say that it is the last one, which an idle
    /// close cannot. Ask with a whole request read and its reply not yet
    /// sent. Each connection gets an interval of service first. A listener
    /// with room or without a queue keeps them all (#264, #268). `silent`
    /// tells whether this peer has yet to send its next request.
    pub(super) fn hand_over(&self, silent: impl FnOnce() -> bool) -> bool {
        let room = self.room;
        if room.open.load(ORDER) < room.rules.connections as u64 { return false; }
        let now = room.now();
        if now.saturating_sub(self.began) < IDLE_MILLIS * MILLI { return false; }
        // At most one worker looks at the listener in each millisecond.
        if room.probed.swap(now / MILLI, ORDER) == now / MILLI { return false; }
        let held = room.claim.load(ORDER);
        if claim_live(held, now) { return false; }
        let waiting = room.holding.load(ORDER) != 0 || poll_read(self.queue.as_raw_fd(), 0) > 0;
        if !waiting || !silent() { return false; }
        if room.claim.compare_exchange(held, claim_word(now, self.index), ORDER, ORDER).is_err() { return false; }
        room.moved.store(now, ORDER);
        true
    }
}

impl<T: TimedRead> Phase<'_, T> {
    /// Only the wait for a request's first byte counts as idle. BufReader
    /// retains bytes, but neither EOF nor an error. Pass both back to the
    /// session instead of reading the transport again (#100, RFC 9112 §9.6).
    /// A quiet connection parts from its worker with WouldBlock.
    pub(super) fn first_byte(&mut self, slot: &Slot<'_>) -> io::Result<bool> {
        if !self.reader.buffer().is_empty() { return Ok(true); }
        let resumed = slot.resume(&mut self.budget);
        // Short budgets go to the keeper, which avoids socket timer rounding.
        if !resumed && (slot.alone() || self.budget.limit <= PROMPT_NANOS) {
            slot.part(&self.budget);
            return Err(io::ErrorKind::WouldBlock.into());
        }
        // Readiness is only a hint, so a resumed wait is capped as well.
        self.probing = true;
        let first = loop {
            let error = match self.fill_buf() {
                Ok(data) => break Ok(!data.is_empty()),
                Err(error) => error,
            };
            if error.kind() == io::ErrorKind::Interrupted {
                self.read_error = None;
                continue;
            }
            // Linux reports SO_RCVTIMEO expiry as EAGAIN. An error arming the
            // timeout never sets timed_out, and a late return has expired.
            if self.timed_out && !self.expired && error.kind() == io::ErrorKind::WouldBlock {
                self.timed_out = false;
                self.read_error = None;
                slot.part(&self.budget);
            }
            break Err(error);
        };
        self.probing = false;
        first
    }
}

#[cfg(test)]
impl Room {
    /// A slot for a scripted transport, with `free` other workers.
    pub(super) fn script<'a>(&'a self, queue: &'a TcpListener, free: u64, budget: Option<Budget>) -> Slot<'a> {
        self.free.store(free, ORDER);
        Slot { room: self, index: 0, queue, began: self.now(), since: Cell::new(1), used: Cell::new(0),
               budget: Cell::new(budget), leaving: Cell::new(false) }
    }
}

impl Guest {
    pub(super) fn slot<'a>(&mut self, room: &'a Room, index: usize, queue: &'a TcpListener) -> Slot<'a> {
        let mut budget = self.budget.take();
        // Its bytes waited for a worker past the deadline. That was our
        // delay, not the client's. Only bytes end a wait, so this can
        // happen once for each request.
        if budget.as_ref().is_some_and(|it| it.remaining() == 0) {
            budget = Some(Budget::start(room.rules.header_timeout));
        }
        Slot {
            room, index, queue, began: self.began, since: Cell::new(self.since),
            used: Cell::new(self.used), budget: Cell::new(budget), leaving: Cell::new(false),
        }
    }
}

/// What a connection leaves behind while its socket is with the session.
pub(super) struct Record {
    second: Option<TcpStream>,
    lease: AddressLease,
    watched: bool,
}

impl Guest {
    pub(super) fn split(self) -> (TcpStream, Record) {
        let Guest { socket, second, lease, watched, .. } = self;
        (socket, Record { second, lease, watched })
    }
}

impl Record {
    pub(super) fn second(&mut self) -> &mut Option<TcpStream> { &mut self.second }

    pub(super) fn join(self, socket: TcpStream, slot: &Slot<'_>) -> Guest {
        Guest {
            socket, second: self.second, lease: self.lease, budget: slot.budget.take(),
            used: slot.used.get(), began: slot.began, since: slot.since.get(),
            deadline: NEVER, watched: self.watched, closing: false,
        }
    }
}

impl Room {
    pub(super) fn new(rules: Rules) -> io::Result<Self> {
        let set = own(linux::epoll_create1(CLOEXEC))?;
        let bell = own(linux::eventfd2(1, CLOEXEC))?;
        let inside = Inside {
            seats: Vec::new(), vacant: Vec::new(), seated: 0, held: None,
            rearm: NEVER, wake: NEVER, news: false, stopping: false,
        };
        Ok(Self {
            set, bell, opened: Instant::now(), rules,
            free: AtomicU64::new(0), open: AtomicU64::new(0), holding: AtomicU64::new(0),
            claim: AtomicU64::new(0), moved: AtomicU64::new(0), probed: AtomicU64::new(NEVER),
            inside: Mutex::new(inside), changed: Condvar::new(),
        })
    }

    fn now(&self) -> u64 { nanos(self.opened.elapsed()).clamp(1, NEVER - 1) }

    fn watch(&self, fd: i32, data: u64, events: u32, known: bool) -> bool {
        let entry = event(events, data);
        let (set, fd) = (self.set.as_raw_fd() as u32, fd as u32);
        if known { linux::epoll_ctl_mod(set, EPOLL_CTL_MOD, fd, Some(&entry)) >= 0 }
        else { linux::epoll_ctl_add(set, EPOLL_CTL_ADD, fd, Some(&entry)) >= 0 }
    }

    /// Look at the accept queue. Call after the whole pool has started.
    pub(super) fn open(&self, listener: &TcpListener) -> io::Result<()> {
        if self.watch(listener.as_raw_fd(), LISTENER, EPOLLIN | EPOLLONESHOT, false) { Ok(()) }
        else { Err(io::ErrorKind::Other.into()) }
    }

    fn expect(&self, listener: &TcpListener) {
        self.watch(listener.as_raw_fd(), LISTENER, EPOLLIN | EPOLLONESHOT, true);
    }

    /// Send every worker home, now and whenever one asks again.
    pub(super) fn ring(&self) { self.watch(self.bell.as_raw_fd(), BELL, EPOLLIN, false); }

    fn tell(&self, inside: &mut Inside) {
        inside.news = true;
        self.changed.notify_all();
    }

    /// Make the keeper look again.
    pub(super) fn notify(&self) {
        let mut inside = self.inside.lock().unwrap();
        self.tell(&mut inside);
    }

    /// Serve connections until the bell rings. `accept` returns None once
    /// admission has closed. `serve` returns the connection if it should
    /// wait here for its next request.
    pub(super) fn work(&self, index: usize, listener: &TcpListener, addresses: &Arc<AddressLimit>, second: bool,
                       accept: &impl Fn() -> Option<Accepted>, serve: &impl Fn(Guest) -> Option<Guest>) {
        let mut next: Option<Guest> = None;
        loop {
            let guest = match next.take() {
                Some(guest) => guest,
                None => {
                    let mut entry = event(0, 0);
                    self.free.fetch_add(1, ORDER);
                    let count = linux::epoll_wait(self.set.as_raw_fd() as u32, &mut entry, 1, u32::MAX);
                    self.free.fetch_sub(1, ORDER);
                    if count != 1 { continue; }
                    let [_, _, _, _, a, b, c, d, e, f, g, h] = entry;
                    let data = u64::from_le_bytes([a, b, c, d, e, f, g, h]);
                    if data == BELL { return; }
                    let found = if data == LISTENER { self.admit(listener, addresses, second, accept) } else { self.take(data) };
                    let Some(guest) = found else { continue; };
                    guest
                }
            };
            if guest.closing {
                let mut guest = guest;
                let left = guest.budget.as_ref().map_or(0, |it| it.remaining());
                finish_output(&mut guest.socket, Duration::from_nanos(left));
                drop(guest);
            } else if let Some(guest) = serve(guest) {
                let Some(refused) = self.sit(guest) else { continue; };
                drop(refused);
            }
            next = self.leave(index, listener);
        }
    }

    // Empty the accept queue. Serve the last client here, since nobody else
    // is behind it. The others wait for a worker like any quiet connection.
    fn admit(&self, listener: &TcpListener, addresses: &Arc<AddressLimit>, second: bool,
             accept: &impl Fn() -> Option<Accepted>) -> Option<Guest> {
        let mut last: Option<Guest> = None;
        for _ in 0..ACCEPT_BATCH {
            let Some(next) = accept() else { return last; };
            let accepted = next.and_then(|(socket, peer)| {
                let duplicate = if second { Some(socket.try_clone()?) } else { None };
                Ok((socket, duplicate, peer))
            });
            let (socket, second, peer) = match accepted {
                Ok(parts) => parts,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(error) if error.kind() == io::ErrorKind::WouldBlock => break,
                Err(_) => {
                    let mut inside = self.inside.lock().unwrap();
                    inside.rearm = self.now().saturating_add(nanos(self.rules.retry_delay));
                    self.tell(&mut inside);
                    return last;
                }
            };
            // Check the address before anybody gives up a place for this client.
            let Some(lease) = AddressLimit::admit(addresses, peer.ip(), &socket) else { continue; };
            let now = self.now();
            {
                let mut inside = self.inside.lock().unwrap();
                if inside.stopping { return last; }
                if self.open.load(ORDER) >= self.rules.connections as u64 {
                    inside.held = Some(Held { socket, second, lease, since: now });
                    self.holding.store(1, ORDER);
                    self.tell(&mut inside);
                    return last;
                }
                self.open.fetch_add(1, ORDER);
            }
            if let Some(mut earlier) = last.replace(fresh(socket, second, lease, now)) {
                earlier.budget = Some(Budget::start(self.rules.header_timeout));
                if self.sit(earlier).is_some() { self.open.fetch_sub(1, ORDER); }
            }
        }
        self.expect(listener);
        last
    }

    fn take(&self, data: u64) -> Option<Guest> {
        let index = (data & u64::from(u32::MAX)) as usize;
        let mut inside = self.inside.lock().unwrap();
        let guest = inside.leave_seat(index, (data >> 32) as u32)?;
        Some(guest)
    }

    // Returns the connection if the kernel cannot watch it.
    fn sit(&self, mut guest: Guest) -> Option<Guest> {
        let now = self.now();
        let mut inside = self.inside.lock().unwrap();
        if inside.stopping { self.close(&mut guest, now); }
        else { guest.deadline = now.saturating_add(guest.budget.as_ref().map_or(0, |it| it.remaining())); }
        let deadline = guest.deadline;
        let refused = inside.seat(guest, |fd, data, known| self.watch(fd, data, EPOLLIN | EPOLLRDHUP | EPOLLONESHOT, known));
        if deadline < inside.wake || inside.held.is_some() || inside.stopping { self.tell(&mut inside); }
        refused
    }

    // Announce the end. The seat then waits briefly for the peer's own end,
    // so that a request already on its way does not turn it into a reset.
    fn close(&self, guest: &mut Guest, now: u64) {
        let _ = guest.socket.shutdown(Shutdown::Write);
        guest.closing = true;
        guest.budget = Some(Budget::start(self.rules.drain_timeout));
        guest.deadline = now.saturating_add(nanos(self.rules.drain_timeout));
    }

    // The worker's connection is gone. A held client takes its place.
    fn leave(&self, index: usize, listener: &TcpListener) -> Option<Guest> {
        let claim = self.claim.load(ORDER);
        if claimed_by(claim, index) {
            self.moved.store(self.now(), ORDER);
            let _ = self.claim.compare_exchange(claim, 0, ORDER, ORDER);
        }
        let mut inside = self.inside.lock().unwrap();
        let Some(held) = inside.held.take() else {
            self.open.fetch_sub(1, ORDER);
            if inside.stopping { self.tell(&mut inside); }
            return None;
        };
        self.holding.store(0, ORDER);
        self.expect(listener);
        Some(fresh(held.socket, held.second, held.lease, self.now()))
    }

    /// Close admission and every quiet connection. Requests in progress go on.
    pub(super) fn stop(&self) {
        let now = self.now();
        let mut inside = self.inside.lock().unwrap();
        if inside.stopping { return; }
        inside.stopping = true;
        inside.held = None;
        self.holding.store(0, ORDER);
        for seat in &mut inside.seats {
            if let Some(guest) = &mut seat.guest {
                if !guest.closing { self.close(guest, now); }
            }
        }
        self.tell(&mut inside);
    }

    /// Whether no connection waits here.
    pub(super) fn is_empty(&self) -> bool { self.inside.lock().unwrap().seated == 0 }

    /// Drop every connection that waits here.
    pub(super) fn clear(&self) {
        let mut inside = self.inside.lock().unwrap();
        inside.held = None;
        for index in 0..inside.seats.len() { drop(inside.evict(index)); }
    }

    /// One round of the keeper: do what is due, then wait at most `left`
    /// for the next deadline or for news.
    pub(super) fn keep(&self, listener: &TcpListener, left: Option<Duration>) {
        let mut inside = self.inside.lock().unwrap();
        if !inside.news {
            let now = self.now();
            let wake = self.tend(&mut inside, listener, now);
            inside.wake = wake;
            let pause = Duration::from_nanos(wake.saturating_sub(now));
            let pause = match left { Some(left) => pause.min(left), None => pause };
            // A new arrival has a later deadline than most, so the keeper
            // seldom needs to hear of one.
            inside = self.changed.wait_timeout(inside, pause.min(Duration::from_secs(3600))).unwrap().0;
        }
        inside.news = false;
    }

    // Returns when to look again.
    fn tend(&self, inside: &mut Inside, listener: &TcpListener, now: u64) -> u64 {
        let mut wake = NEVER;
        if inside.rearm <= now {
            inside.rearm = NEVER;
            if !inside.stopping { self.expect(listener); }
        }
        wake = wake.min(inside.rearm);
        for index in 0..inside.seats.len() {
            let Some(guest) = &mut inside.seats[index].guest else { continue; };
            if guest.deadline <= now {
                if guest.closing {
                    drop(inside.evict(index));
                    self.open.fetch_sub(1, ORDER);
                    continue;
                }
                // Bytes in time are a request, however long they wait for a worker.
                if readable(&guest.socket) { guest.deadline = NEVER; guest.since = NEVER; }
                else { self.close(guest, now); }
            }
            wake = wake.min(guest.deadline);
        }
        if inside.held.is_some() { wake = wake.min(self.make_room(inside, listener, now)); }
        // Deadlines this close together share one look.
        wake.max(now + MILLI)
    }

    fn make_room(&self, inside: &mut Inside, listener: &TcpListener, now: u64) -> u64 {
        let soon = now + IDLE_MILLIS * MILLI;
        if self.open.load(ORDER) < self.rules.connections as u64 {
            let Some(held) = inside.held.take() else { return NEVER; };
            self.open.fetch_add(1, ORDER);
            self.holding.store(0, ORDER);
            self.expect(listener);
            // No worker is at hand here. Its first byte will call one.
            let mut guest = fresh(held.socket, held.second, held.lease, now);
            guest.budget = Some(Budget::start(self.rules.header_timeout));
            guest.deadline = now.saturating_add(nanos(self.rules.header_timeout));
            let refused = inside.seat(guest, |fd, data, known| self.watch(fd, data, EPOLLIN | EPOLLRDHUP | EPOLLONESHOT, known));
            if refused.is_some() { self.open.fetch_sub(1, ORDER); }
            return soon;
        }
        // A reply is already making room for this client.
        if claim_live(self.claim.load(ORDER), now) { return soon; }
        let since = inside.held.as_ref().map_or(now, |held| held.since);
        let grace = since + GRACE_MILLIS * MILLI;
        if now < grace { return grace; }
        let need = patience(self.moved.load(ORDER), now) * MILLI;
        loop {
            let mut longest: Option<(usize, u64)> = None;
            for (index, seat) in inside.seats.iter().enumerate() {
                let Some(guest) = &seat.guest else { continue; };
                // The connection already chosen for this client is still closing.
                if guest.closing { return soon; }
                if longest.is_none_or(|(_, least)| guest.since < least) { longest = Some((index, guest.since)); }
            }
            let Some((index, since)) = longest else { return soon; };
            if since == NEVER { return soon; }
            if now < since.saturating_add(need) { return soon.min(since.saturating_add(need)); }
            let Some(guest) = &mut inside.seats[index].guest else { return soon; };
            // Its next request is here. It waits for a worker, not we for it.
            if readable(&guest.socket) { guest.since = NEVER; continue; }
            self.close(guest, now);
            return soon.min(guest.deadline);
        }
    }
}

fn fresh(socket: TcpStream, second: Option<TcpStream>, lease: AddressLease, now: u64) -> Guest {
    Guest {
        socket, second, lease, budget: None, used: 0, began: now, since: now,
        deadline: NEVER, watched: false, closing: false,
    }
}

impl Inside {
    // Put the guest in its seat before the kernel may report it. Both under
    // the lock, so the keeper cannot close the descriptor in between.
    fn seat(&mut self, mut guest: Guest, watch: impl FnOnce(i32, u64, bool) -> bool) -> Option<Guest> {
        let index = match self.vacant.pop() {
            Some(index) => index,
            None => { self.seats.push(Seat { turn: 0, guest: None }); self.seats.len() - 1 }
        };
        let (fd, known) = (guest.socket.as_raw_fd(), guest.watched);
        guest.watched = true;
        self.seats[index].guest = Some(guest);
        self.seated += 1;
        if watch(fd, token(index, self.seats[index].turn), known) { None } else { self.evict(index) }
    }

    fn leave_seat(&mut self, index: usize, turn: u32) -> Option<Guest> {
        if self.seats.get(index)?.turn != turn { return None; }
        self.evict(index)
    }

    fn evict(&mut self, index: usize) -> Option<Guest> {
        let guest = self.seats[index].guest.take()?;
        self.seats[index].turn = self.seats[index].turn.wrapping_add(1);
        self.seated -= 1;
        self.vacant.push(index);
        Some(guest)
    }
}

#[cfg(test)]
#[test]
fn a_claim_belongs_to_one_worker_and_lapses() {
    let ms = MILLI;
    let word = claim_word(5000 * ms + 999_999, 16_384);
    assert!(claimed_by(word, 16_384) && !claimed_by(word, 16_383) && !claimed_by(0, 0));
    assert!(claim_live(word, 5000 * ms) && claim_live(word, 5100 * ms - 1));
    assert!(!claim_live(word, 5100 * ms) && !claim_live(0, 5000 * ms));
    // The first worker's claim must differ from a free one.
    assert!(claimed_by(claim_word(0, 0), 0));
    assert_eq!(patience(0, 50 * ms), IDLE_MILLIS);
    assert_eq!(patience(5000 * ms, 5100 * ms - 1), QUIET_MILLIS);
    assert_eq!(patience(5000 * ms, 5100 * ms), IDLE_MILLIS);
}

#[cfg(test)]
#[test]
fn held_clients_are_served_in_order() {
    use std::io::{Read, Write};
    let options = super::ServerOptions { workers: 1, max_connections: 1, ..super::ServerOptions::default() };
    let server = super::Server::bind("127.0.0.1:0", options).unwrap();
    let address = server.listener.local_addr().unwrap();
    let served = Mutex::new(Vec::new());
    std::thread::scope(|scope| {
        let graceful = server.graceful(Duration::from_secs(5)).unwrap();
        let control = graceful.shutdown_handle();
        let served = &served;
        scope.spawn(move || graceful.serve(|request| {
            served.lock().unwrap().push(request.path().to_owned());
            super::Response::text(200, "ok")
        }).unwrap());
        // The first connection stays quiet and must make room for the rest.
        let mut clients = Vec::new();
        for name in ["/0", "/1", "/2", "/3"] {
            let mut client = TcpStream::connect(address).unwrap();
            client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            let end = if name == "/0" { "" } else { "Connection: close\r\n" };
            client.write_all(format!("GET {name} HTTP/1.1\r\nHost: x\r\n{end}\r\n").as_bytes()).unwrap();
            clients.push(client);
        }
        for mut client in clients {
            let mut reply = Vec::new();
            let _ = client.read_to_end(&mut reply);
            assert!(reply.starts_with(b"HTTP/1.1 200 "), "{:?}", String::from_utf8_lossy(&reply));
        }
        control.stop().unwrap();
    });
    assert_eq!(*served.lock().unwrap(), ["/0", "/1", "/2", "/3"]);
}

#[cfg(test)]
#[test]
fn stop_ends_quiet_connections_and_nothing_else() {
    use std::io::{Read, Write};
    let options = super::ServerOptions { workers: 2, ..super::ServerOptions::default() };
    let server = super::Server::bind("127.0.0.1:0", options).unwrap();
    let address = server.listener.local_addr().unwrap();
    let served = AtomicU64::new(0);
    std::thread::scope(|scope| {
        let graceful = server.graceful(Duration::from_secs(5)).unwrap();
        let control = graceful.shutdown_handle();
        let served = &served;
        let run = scope.spawn(move || graceful.serve(|request| {
            served.fetch_add(1, ORDER);
            if request.path() == "/slow" { std::thread::sleep(Duration::from_millis(400)); }
            super::Response::text(200, "ok")
        }).unwrap());
        let connect = || {
            let client = TcpStream::connect(address).unwrap();
            client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
            client
        };
        let get = |client: &mut TcpStream, path: &str| {
            client.write_all(format!("GET {path} HTTP/1.1\r\nHost: x\r\n\r\n").as_bytes()).unwrap();
        };
        let mut quiet = Vec::new();
        for _ in 0..50 {
            let mut client = connect();
            get(&mut client, "/");
            let mut reply = [0; 512];
            assert!(client.read(&mut reply).unwrap() > 0);
            quiet.push(client);
        }
        // Both workers are busy, and one more request waits for them.
        let (mut one, mut two) = (connect(), connect());
        get(&mut one, "/slow");
        get(&mut two, "/slow");
        std::thread::sleep(Duration::from_millis(150));
        let mut late = quiet.pop().unwrap();
        get(&mut late, "/late");
        std::thread::sleep(Duration::from_millis(50));
        let started = Instant::now();
        control.stop().unwrap();
        for client in &mut quiet { assert_eq!(client.read(&mut [0; 8]).unwrap(), 0); }
        assert!(started.elapsed() < Duration::from_millis(150), "{:?}", started.elapsed());
        for client in [&mut one, &mut two] {
            let mut reply = Vec::new();
            client.read_to_end(&mut reply).unwrap();
            assert!(reply.starts_with(b"HTTP/1.1 200 "));
        }
        let mut reply = Vec::new();
        let _ = late.read_to_end(&mut reply);
        assert!(reply.is_empty());
        assert_eq!(run.join().unwrap(), super::ShutdownResult::Drained);
        assert!(started.elapsed() < Duration::from_secs(1));
    });
    assert_eq!(served.load(ORDER), 52);
}
