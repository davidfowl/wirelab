//! Let a quiet connection wait without a worker (#270, spec/CONNECTIONS.md).
//!
//! One epoll set holds the listener and every connection that waits for a
//! request. Free workers block on that set. A worker owns a connection from
//! its first byte until the reply is finished, and hands it back here when no
//! next request follows. A request head that arrives slowly comes back as
//! well, with the bytes so far (#291). The thread that called serve keeps the time: it
//! closes what has waited too long and makes room when the listener is full.
use super::phase::{Input, finish_output, AddressLease, AddressLimit, Budget, Phase, TimedRead, IDLE_MILLIS, ORDER, PROMPT_NANOS};
use super::shutdown::{poll_read, unread};
use super::{line_table, message, ExchangeOutcome, Timers};
use std::cell::Cell;
use std::io::{self, BufRead, BufReader};
use std::net::{Shutdown, SocketAddr, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::sync::atomic::{AtomicBool, AtomicU64};
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

#[cfg(feature = "contracts")]
use std::os::linux;
#[cfg(not(feature = "contracts"))]
use super::shutdown::linux;

// While last replies make room, a connection must have waited this long
// before it is closed without a word.
const QUIET_MILLIS: u64 = 1000;
// A connection that was already quiet when a reply made room keeps its place
// this long, from the start of its wait (#478). Blood has the same rule.
const RETURN_MILLIS: u64 = 600;
// The least that a late head gets back, to read what has arrived.
const LATE_LEAST: u64 = 100_000_000;
// A held client gives finished replies this long to make room first.
const GRACE_MILLIS: u64 = 50;
const MILLI: u64 = 1_000_000;
const NEVER: u64 = u64::MAX;
// Clients accepted before looking at the connections again.
const ACCEPT_BATCH: usize = 64;
// Messages from this size on use blocks that the allocator shares between
// threads and keeps. They go back to the system after a rest.
const LARGE_BYTES: usize = 256 * 1024;
const LARGE_REST_NANOS: u64 = 500 * MILLI;

// Linux x86-64.
const CLOEXEC: u32 = 0o2_000_000;
const EPOLL_CTL_ADD: u32 = 1;
const EPOLL_CTL_MOD: u32 = 3;
const EPOLLIN: u32 = 1;
const EPOLLOUT: u32 = 4;
const EPOLLRDHUP: u32 = 0x2000;
const EPOLLONESHOT: u32 = 1 << 30;

// What an event refers to. A seat packs its turn above its index.
const LISTENER: u64 = u64::MAX;
const BELL: u64 = u64::MAX - 1;

// Only the TCP listener owns slots. Its transport can say whether input is
// ready. Hosted transports supply their own wait policy.
pub(super) type Idle<'a, T> = (&'a Slot<'a>, &'a dyn Fn(&T, u32) -> bool);

pub(super) type Accepted = io::Result<(TcpStream, SocketAddr)>;

/// The limits of one listener.
#[derive(Clone, Copy)]
pub(super) struct Rules {
    pub(super) connections: usize,
    pub(super) header_timeout: Duration,
    pub(super) body_timeout: Duration,
    pub(super) write_timeout: Duration,
    pub(super) unsent: usize,
    pub(super) drain_timeout: Duration,
    pub(super) retry_delay: Duration,
}

/// A connection between two workers. It keeps the reader if that holds bytes,
/// such as a request sent behind one whose reply is still going out.
pub(super) enum Link {
    Bare(TcpStream),
    Buffered(BufReader<TcpStream>),
}

impl Link {
    pub(super) fn reader(self) -> BufReader<TcpStream> {
        match self { Self::Bare(socket) => BufReader::new(socket), Self::Buffered(reader) => reader }
    }

    pub(super) fn new(reader: BufReader<TcpStream>) -> Self {
        if reader.buffer().is_empty() { Self::Bare(reader.into_inner()) } else { Self::Buffered(reader) }
    }
}

impl std::ops::Deref for Link {
    type Target = TcpStream;
    fn deref(&self) -> &TcpStream {
        match self { Self::Bare(socket) => socket, Self::Buffered(reader) => reader.get_ref() }
    }
}

impl std::ops::DerefMut for Link {
    fn deref_mut(&mut self) -> &mut TcpStream {
        match self { Self::Bare(socket) => socket, Self::Buffered(reader) => reader.get_mut() }
    }
}

/// A connection and all that must follow it from one worker to the next.
pub(super) struct Guest {
    pub(super) socket: Link,
    // A graceful listener ends a blocked read or write through this one.
    pub(super) second: Option<TcpStream>,
    lease: AddressLease,
    // None until a worker or a seat starts the wait for its first request.
    budget: Option<Budget>,
    // The part of a request head that has arrived. Empty between requests.
    kept: Vec<u8>,
    // An unfinished body, once its request has been admitted.
    upload: Option<Box<Upload>>,
    // The timeouts its socket has now. See `Timers`.
    timers: Timers,
    // Its time is up. A worker still has to end it.
    over: bool,
    // Whether a request has already been forgiven our own delay.
    late: bool,
    used: usize,
    began: u64,
    since: u64,
    // When a worker last let go of it.
    sat: u64,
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
    // New clients stay in the kernel's queue. See `stuck`.
    deaf: bool,
    // When to look at the listener again after a failed accept.
    rearm: u64,
    // When the keeper wakes next, and whether somebody has news for it.
    wake: u64,
    news: bool,
    stopping: bool,
    // Unfinished heads that ended here, for the keeper to report.
    expired: usize,
    cancelled: usize,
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
    // Only an inherited listener with a preparation window needs to
    // distinguish an empty room from an accept still being published.
    preparable: bool,
    preparing: AtomicBool,
    accepting: AtomicU64,
    // Who is making room with a last reply, when that last happened, and
    // the last millisecond in which a reply looked for a waiting client.
    claim: AtomicU64,
    moved: AtomicU64,
    probed: AtomicU64,
    // Bytes of replies that wait here for their client.
    unsent: AtomicU64,
    // When a worker first let go of a large message since the keeper last
    // returned such memory, or 0 (#257).
    large: AtomicU64,
    inside: Mutex<Inside>,
    changed: Condvar,
}

/// An admitted request that waits for its client. The next worker reads the
/// head again and goes on from here. It owns the capacity that the body budget
/// and the endpoint's limits have given it, so only a worker may end it.
pub(super) struct Upload {
    pub(super) head: Vec<u8>,
    // The pressure decision at its admission. A later sample cannot change it.
    pub(super) draining: bool,
    pub(super) stage: Stage,
    // Its share of `Room::unsent`.
    pub(super) unsent: usize,
}

pub(super) enum Stage {
    // The content so far of a body that is still arriving.
    Body(Vec<u8>, super::request_body::Paused),
    // An upload that a handler takes in pieces. It has all that came.
    Pieces(super::Receiver, super::request_body::Paused),
    // A reply that the client has yet to read.
    Reply(super::Reply),
}

impl Upload {
    fn events(&self) -> u32 {
        // A client that sends more while it reads must not wake a worker.
        match self.stage { Stage::Body(..) | Stage::Pieces(..) => EPOLLIN | EPOLLRDHUP, Stage::Reply(_) => EPOLLOUT }
    }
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
    kept: Cell<Vec<u8>>,
    upload: Cell<Option<Box<Upload>>>,
    late: bool,
    // The timeouts its socket has between two visits.
    pub(super) timers: Cell<Timers>,
    leaving: Cell<bool>,
    large: Cell<bool>,
    // The listener ended it while no worker had it.
    pub(super) over: bool,
}

impl Drop for Slot<'_> {
    // The session has ended, so what it held is free.
    fn drop(&mut self) { self.freed(); }
}

// One word holds the claim, so nobody can see a new owner with an old time.
// Milliseconds go above the worker's number plus one. Zero is free.
fn claim_word(now: u64, index: usize) -> u64 { now / MILLI * 65536 + index as u64 + 1 }

fn claimed_by(held: u64, index: usize) -> bool { held % 65536 == index as u64 + 1 }

// A peer that never reads its last reply cannot hold the claim for longer.
fn claim_live(held: u64, now: u64) -> bool {
    held != 0 && now / MILLI < held / 65536 + IDLE_MILLIS
}

// How long a connection that is silent since then keeps its place while a
// client waits.
fn patience(moved: u64, since: u64, now: u64) -> u64 {
    // The busy ones have had their interval at the same time as this one. Let
    // their next replies make room first.
    let least = IDLE_MILLIS + GRACE_MILLIS;
    if moved == 0 { least }
    else if now < moved.saturating_add(IDLE_MILLIS * MILLI) { QUIET_MILLIS }
    else if moved >= since { RETURN_MILLIS }
    else { least }
}

fn nanos(time: Duration) -> u64 { u64::try_from(time.as_nanos()).unwrap_or(NEVER) }

pub(super) fn own(fd: isize) -> io::Result<OwnedFd> {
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

/// Whether bytes, an end or an error come within so many milliseconds.
pub(super) fn readable(socket: &TcpStream, millis: u32) -> bool { !matches!(unread(socket, millis), Ok(false)) }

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

    /// The request that this visit continues.
    pub(super) fn upload(&self) -> Option<Box<Upload>> {
        let upload = self.upload.take()?;
        self.room.unsent.fetch_sub(upload.unsent as u64, ORDER);
        Some(upload)
    }

    /// A parked write retains the whole current buffer, including any sent
    /// prefix and chunk framing (RFC 9112 §7.1). An oversized write keeps
    /// its worker. Shed waiting replies on aggregate pressure. This policy
    /// is independent of upload credit so small uploads need not stall
    /// unrelated connections behind a slow reader (#4, #9).
    pub(super) fn holds(&self, bytes: usize) -> bool {
        let most = self.room.rules.unsent as u64;
        if bytes as u64 > most { return false; }
        let held = self.room.unsent.fetch_add(bytes as u64, ORDER) + bytes as u64;
        if held > most { self.room.shed(); }
        true
    }

    /// Note a message whose memory the allocator keeps once it is free.
    pub(super) fn handles(&self, bytes: usize) { if bytes >= LARGE_BYTES { self.large.set(true); } }

    /// The last message is gone. A worker can stay with its client for many
    /// requests, so do not wait for the end of the visit.
    pub(super) fn freed(&self) { if self.large.replace(false) { self.room.let_go(); } }

    /// The memory of a finished head, for the next one.
    pub(super) fn recycle(&self, mut head: Vec<u8>) {
        head.clear();
        self.kept.set(head);
    }

    pub(super) fn keep_upload(&self, upload: Upload) { self.upload.set(Some(Box::new(upload))); }

    pub(super) fn uploading(&self) -> bool {
        let upload = self.upload.take();
        let there = upload.is_some();
        self.upload.set(upload);
        there
    }

    /// Whether this visit continues a request head.
    pub(super) fn begun(&self) -> bool {
        let kept = self.kept.take();
        let begun = !kept.is_empty();
        self.kept.set(kept);
        begun
    }

    /// RFC 9112 §9.6. A reply can say that it is the last one, which an idle
    /// close cannot. Ask with a whole request read and its reply not yet
    /// sent. Each connection gets an interval of service first. A listener
    /// with room or without a queue keeps them all (#264, #268). `silent`
    /// tells whether this peer has yet to send its next request, or has had
    /// its share of requests.
    pub(super) fn hand_over(&self, silent: impl FnOnce() -> bool) -> bool {
        let room = self.room;
        if room.open.load(ORDER) < room.rules.connections as u64 { return false; }
        let now = room.now();
        if now.saturating_sub(self.began) < IDLE_MILLIS * MILLI { return false; }
        // At most one worker looks at the listener in each millisecond.
        if room.probed.swap(now / MILLI, ORDER) == now / MILLI { return false; }
        let held = room.claim.load(ORDER);
        if claim_live(held, now) { return false; }
        let waiting = room.holding.load(ORDER) != 0
            || (!room.preparing.load(ORDER) && poll_read(self.queue.as_raw_fd(), 0) > 0);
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
        self.patience = PROMPT_NANOS;
        let first = self.fill_buf().map(|data| !data.is_empty());
        if let Err(error) = &first {
            // Linux reports SO_RCVTIMEO expiry as EAGAIN. An error arming the
            // timeout never sets timed_out, and a late return has expired.
            if self.timed_out && !self.expired && error.kind() == io::ErrorKind::WouldBlock {
                self.timed_out = false;
                self.read_error = None;
                slot.part(&self.budget);
            }
        }
        self.patience = u64::MAX;
        first
    }
}

/// A request as it arrives. It remembers what the parser has taken of a
/// head, a chunk line or a trailer section, so that another worker can start
/// that part over when the next byte is slow. The parser itself never knows.
/// Content is not remembered here. A caller's own transport has no `idle`
/// and simply waits.
pub(super) struct Intake<'a, T> {
    pub(super) phase: Phase<'a, T>,
    idle: Option<Idle<'a, T>>,
    kept: Vec<u8>,
    at: usize,
    head: bool,
    // Whether bytes taken now must be remembered.
    parsing: bool,
    // How long this visit may still hold its worker for a slow peer.
    patience: u64,
    // Whether the content so far has earned a last millisecond.
    earned: bool,
}

// Whether these bytes only lengthen an unfinished line. Then a parse would
// learn nothing, and a head sent byte by byte costs no parse per byte. The
// parser sees every end of line, bad byte and line over the limit at once.
fn lengthens(kept: &[u8], data: &[u8]) -> bool {
    let line = kept.iter().rev().take(message::LINE_WIRE).take_while(|&&byte| byte != b'\n').count();
    if line + data.len() > message::LINE_WIRE - 2 { return false; }
    let mut after_cr = kept.last() == Some(&b'\r');
    data.iter().all(|&byte| match line_table::step(byte, after_cr) {
        1 => true,
        2 => { after_cr = true; true }
        _ => false,
    })
}

impl<'a, T: TimedRead> Intake<'a, T> {
    /// A request head. `again` holds a complete one that was read before.
    pub(super) fn head(phase: Phase<'a, T>, idle: Option<Idle<'a, T>>, again: Option<Vec<u8>>) -> Self {
        let mut this = Self { phase, idle, kept: Vec::new(), at: 0, head: true, parsing: idle.is_some(), patience: PROMPT_NANOS, earned: false };
        if let Some(bytes) = again { this.kept = bytes; }
        else if let Some((slot, _)) = idle { this.kept = slot.kept.take(); }
        this
    }

    /// A request body. `partial` holds the bytes of an unfinished chunk line
    /// or trailer section, on a later visit.
    pub(super) fn body(phase: Phase<'a, T>, idle: Option<Idle<'a, T>>, partial: Option<Vec<u8>>) -> Self {
        let mut this = Self { phase, idle, kept: Vec::new(), at: 0, head: false, parsing: false, patience: PROMPT_NANOS, earned: false };
        if let (Some((slot, _)), Some(bytes)) = (idle, partial) {
            slot.resume(&mut this.phase.budget);
            this.kept = bytes;
            this.patience = 0;
        }
        this
    }

    /// Wait for a request to begin, or for the rest of a head that has.
    pub(super) fn begin(&mut self, whole: bool) -> io::Result<bool> {
        let Some((slot, _)) = self.idle else { return Ok(true); };
        self.phase.saw_byte |= whole;
        if whole { return Ok(true); }
        if self.kept.is_empty() { return self.phase.first_byte(slot); }
        slot.resume(&mut self.phase.budget);
        self.phase.saw_byte = true;
        // One wait has brought this head here. Do not hold a worker again.
        self.patience = 0;
        self.stuck()?;
        Ok(true)
    }

    // Take what has arrived. Part again if the parser could not use it.
    fn stuck(&mut self) -> io::Result<()> {
        let Some((slot, _)) = self.idle else { return Ok(()); };
        let count = self.fill_socket()?.len();
        // The parser reports a truncated request.
        if count == 0 || !lengthens(&self.kept, self.phase.reader.buffer()) { return Ok(()); }
        self.kept.extend_from_slice(self.phase.reader.buffer());
        self.phase.consume(count);
        Err(self.part(slot))
    }

    /// Before a chunk line or a trailer section, new or partly read.
    pub(super) fn open(&mut self) -> io::Result<()> {
        self.parsing = self.idle.is_some();
        if self.kept.is_empty() { return Ok(()); }
        self.stuck()
    }

    /// It is complete. Content may follow.
    pub(super) fn close(&mut self) {
        self.parsing = false;
        self.kept.clear();
        self.at = 0;
    }

    pub(super) fn holds(&self) -> bool { !self.phase.reader.buffer().is_empty() }

    /// The whole body is here.
    pub(super) fn done(self) -> Phase<'a, T> { self.phase }

    /// The bytes of a complete head.
    pub(super) fn finish(self) -> Vec<u8> { self.kept }

    /// The bytes of a part that is not complete, after parting.
    pub(super) fn partial(&mut self) -> Vec<u8> { std::mem::take(&mut self.kept) }

    // #101. More time for the content that came, and more patience too.
    pub(super) fn extend(&mut self, seconds: u64) {
        self.phase.extend(seconds);
        self.patience = PROMPT_NANOS;
        self.earned = true;
    }

    // Give the connection back, with an unfinished head. The session stores
    // an unfinished body, which is more than these bytes.
    fn part(&mut self, slot: &Slot<'_>) -> io::Error {
        if self.head { slot.kept.set(std::mem::take(&mut self.kept)); }
        slot.part(&self.phase.budget);
        io::ErrorKind::WouldBlock.into()
    }

    // Wait a moment for bytes on their way. If no other worker is free, or
    // this visit has waited enough, let the connection wait without a worker.
    fn fill_socket(&mut self) -> io::Result<&[u8]> {
        if !self.phase.at_hand() { self.input(&mut |reader| reader.fill_buf().map(|data| data.len()))?; }
        Ok(self.phase.reader.buffer())
    }

    /// One read, unless the connection should rather wait elsewhere.
    pub(super) fn input(&mut self, read: Input<'_, T>) -> io::Result<usize> {
        if let Some((slot, ready)) = self.idle {
            if self.phase.reader.buffer().is_empty() {
                let before = self.phase.budget.remaining();
                if self.patience == 0 || slot.alone() || before <= PROMPT_NANOS {
                    // Parting at each short gap would slow a fast upload down.
                    let socket = self.phase.reader.get_ref();
                    let there = before == 0 || ready(socket, 0)
                        || std::mem::take(&mut self.earned) && ready(socket, 1);
                    if !there { return Err(self.part(slot)); }
                    self.phase.ready = true;
                    return self.phase.through_pauses(read);
                }
                self.phase.patience = self.patience;
                let count = 'read: {
                    let error = match self.phase.through_pauses(read) {
                        Ok(count) => break 'read Some(count),
                        Err(error) => error,
                    };
                    if self.phase.timed_out && !self.phase.expired && error.kind() == io::ErrorKind::WouldBlock {
                        self.phase.timed_out = false;
                        self.phase.read_error = None;
                        break 'read None;
                    }
                    return Err(error);
                };
                self.phase.patience = u64::MAX;
                let Some(count) = count else { return Err(self.part(slot)); };
                self.patience = self.patience.saturating_sub(before.saturating_sub(self.phase.budget.remaining()));
                return Ok(count);
            }
        }
        self.phase.through_pauses(read)
    }
}

impl<T: TimedRead> io::Read for Intake<'_, T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let data = self.fill_buf()?;
        let count = data.len().min(dst.len());
        dst[..count].copy_from_slice(&data[..count]);
        self.consume(count);
        Ok(count)
    }
}

impl<T: TimedRead> BufRead for Intake<'_, T> {
    fn fill_buf(&mut self) -> io::Result<&[u8]> {
        if self.at < self.kept.len() { return Ok(&self.kept[self.at..]); }
        self.fill_socket()
    }

    fn consume(&mut self, count: usize) {
        if self.at < self.kept.len() { self.at += count; return; }
        if self.parsing {
            self.kept.extend_from_slice(&self.phase.reader.buffer()[..count]);
            self.at = self.kept.len();
        }
        self.phase.consume(count);
    }
}

#[cfg(test)]
impl Room {
    /// A slot for a scripted transport, with `free` other workers.
    pub(super) fn script<'a>(&'a self, queue: &'a TcpListener, free: u64, budget: Option<Budget>) -> Slot<'a> {
        self.free.store(free, ORDER);
        Slot { room: self, index: 0, queue, began: self.now(), since: Cell::new(1), used: Cell::new(0),
               budget: Cell::new(budget), kept: Cell::new(Vec::new()), upload: Cell::new(None),
               timers: Cell::default(), late: false, leaving: Cell::new(false), large: Cell::new(false), over: false }
    }
}

impl Guest {
    pub(super) fn slot<'a>(&mut self, room: &'a Room, index: usize, queue: &'a TcpListener) -> Slot<'a> {
        let mut budget = self.budget.take();
        // Its bytes waited for a worker past the deadline. That was our
        // delay, not the client's. Once for each request.
        let mut late = self.late;
        if !late && !self.over && budget.as_ref().is_some_and(|it| it.remaining() == 0) {
            budget = Some(Budget::start(match self.upload.as_ref().map(|it| &it.stage) {
                // What came in time is in the socket already. So give back only
                // the time since a worker last had it. A head that arrives byte
                // by byte would otherwise get twice its limit (#434).
                None => Duration::from_nanos(room.now().saturating_sub(self.sat).max(LATE_LEAST)).min(room.rules.header_timeout),
                Some(Stage::Body(..) | Stage::Pieces(..)) => room.rules.body_timeout,
                Some(Stage::Reply(_)) => room.rules.write_timeout,
            }));
            late = true;
        }
        Slot {
            room, index, queue, began: self.began, since: Cell::new(self.since),
            used: Cell::new(self.used), budget: Cell::new(budget),
            kept: Cell::new(std::mem::take(&mut self.kept)), upload: Cell::new(self.upload.take()),
            timers: Cell::new(std::mem::take(&mut self.timers)), late, leaving: Cell::new(false), large: Cell::new(false), over: self.over,
        }
    }
}

impl Guest {
    // An admitted request that must end now. The kernel reports the closed
    // socket, whatever we watch it for, and a worker does the rest.
    fn finish(&mut self) {
        self.over = true;
        self.deadline = NEVER;
        let _ = self.socket.shutdown(Shutdown::Both);
    }
}

/// What a connection leaves behind while its socket is with the session.
pub(super) struct Record {
    second: Option<TcpStream>,
    lease: AddressLease,
    watched: bool,
}

impl Guest {
    pub(super) fn split(self) -> (Link, Record) {
        let Guest { socket, second, lease, watched, .. } = self;
        (socket, Record { second, lease, watched })
    }
}

impl Record {
    pub(super) fn second(&mut self) -> &mut Option<TcpStream> { &mut self.second }

    pub(super) fn join(self, socket: Link, slot: &Slot<'_>) -> Guest {
        let (kept, upload) = (slot.kept.take(), slot.upload.take());
        // A request that has begun keeps its place in a full listener.
        let begun = !kept.is_empty() || upload.is_some();
        let (since, late) = if begun { (NEVER, slot.late) } else { (slot.since.get(), false) };
        Guest {
            socket, second: self.second, lease: self.lease, budget: slot.budget.take(),
            kept, upload, timers: slot.timers.take(), over: false, late, used: slot.used.get(), began: slot.began, since, sat: 0,
            deadline: NEVER, watched: self.watched, closing: false,
        }
    }
}

impl Room {
    pub(super) fn new(rules: Rules, preparable: bool) -> io::Result<Self> {
        let set = own(linux::epoll_create1(CLOEXEC))?;
        let bell = own(linux::eventfd2(1, CLOEXEC))?;
        let inside = Inside {
            seats: Vec::new(), vacant: Vec::new(), seated: 0, held: None, deaf: false,
            rearm: NEVER, wake: NEVER, news: false, stopping: false, expired: 0, cancelled: 0,
        };
        Ok(Self {
            preparable, preparing: AtomicBool::new(false), accepting: AtomicU64::new(0),
            set, bell, opened: Instant::now(), rules,
            free: AtomicU64::new(0), open: AtomicU64::new(0), holding: AtomicU64::new(0),
            claim: AtomicU64::new(0), moved: AtomicU64::new(0), probed: AtomicU64::new(NEVER), unsent: AtomicU64::new(0),
            large: AtomicU64::new(0),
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
                    let found = if data == LISTENER {
                        // #276. Count before taking the accept lock. A successful
                        // accept can still be between the syscall and open/held.
                        if self.preparable { self.accepting.fetch_add(1, ORDER); }
                        let guest = self.admit(listener, addresses, second, accept);
                        if self.preparable {
                            self.accepting.fetch_sub(1, ORDER);
                            if self.preparing.load(ORDER) { self.notify(); }
                        }
                        guest
                    } else { self.take(data) };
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
            if self.open.load(ORDER) >= self.rules.connections as u64 {
                let mut inside = self.inside.lock().unwrap();
                if self.stuck(&inside) {
                    inside.deaf = true;
                    return last;
                }
            }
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

    // Whether every place belongs to a request that waits for its client. Then
    // nobody can make room, and a client accepted now could only be held. In
    // the kernel's queue another process can still serve it after a stop.
    fn stuck(&self, inside: &Inside) -> bool {
        self.open.load(ORDER) >= self.rules.connections as u64
            && inside.seated >= self.rules.connections
            && inside.seats.iter().flat_map(|seat| &seat.guest)
                .all(|guest| !guest.closing && (guest.upload.is_some() || !guest.kept.is_empty()))
    }

    fn take(&self, data: u64) -> Option<Guest> {
        let index = (data & u64::from(u32::MAX)) as usize;
        let mut inside = self.inside.lock().unwrap();
        let guest = inside.leave_seat(index, (data >> 32) as u32)?;
        if inside.stopping { self.tell(&mut inside); }
        Some(guest)
    }

    // Returns the connection if the kernel cannot watch it.
    fn sit(&self, mut guest: Guest) -> Option<Guest> {
        #[cfg(test)]
        compare_timeouts(&guest);
        let now = self.now();
        guest.sat = now;
        let mut inside = self.inside.lock().unwrap();
        if inside.stopping && guest.upload.is_none() {
            if !guest.kept.is_empty() { inside.cancelled += 1; }
            self.close(&mut guest, now);
        }
        else { guest.deadline = now.saturating_add(guest.budget.as_ref().map_or(0, |it| it.remaining())); }
        let deadline = guest.deadline;
        let events = guest.upload.as_ref().map_or(EPOLLIN | EPOLLRDHUP, |it| it.events());
        let refused = inside.seat(guest, |fd, data, known| self.watch(fd, data, events | EPOLLONESHOT, known));
        if deadline < inside.wake || inside.held.is_some() || inside.deaf || inside.stopping { self.tell(&mut inside); }
        refused
    }

    // Announce the end. The seat then waits briefly for the peer's own end,
    // so that a request already on its way does not turn it into a reset.
    fn close(&self, guest: &mut Guest, now: u64) {
        let _ = guest.socket.shutdown(Shutdown::Write);
        guest.closing = true;
        guest.kept = Vec::new();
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
            if inside.stopping || inside.deaf || self.preparing.load(ORDER) { self.tell(&mut inside); }
            return None;
        };
        self.holding.store(0, ORDER);
        self.expect(listener);
        Some(fresh(held.socket, held.second, held.lease, self.now()))
    }

    // Called under the accept lock. Neither method takes the room lock.
    pub(super) fn close_queue(&self) { self.preparing.store(true, ORDER); }

    // After the gate closes, check in transfer order. A held client is
    // promoted before holding falls, or takes a departing worker's place.
    pub(super) fn returned_queue(&self) -> bool {
        self.accepting.load(ORDER) == 0 && self.holding.load(ORDER) == 0 && self.is_empty()
    }

    /// Close admission and every quiet connection. Requests in progress go on.
    pub(super) fn stop(&self) {
        let now = self.now();
        let mut inside = self.inside.lock().unwrap();
        if inside.stopping { return; }
        inside.stopping = true;
        inside.held = None;
        self.holding.store(0, ORDER);
        let mut cancelled = 0;
        for seat in &mut inside.seats {
            if let Some(guest) = &mut seat.guest {
                // This request was admitted. It has the grace period.
                if guest.upload.is_some() { continue; }
                if !guest.kept.is_empty() { cancelled += 1; }
                if !guest.closing { self.close(guest, now); }
            }
        }
        inside.cancelled += cancelled;
        self.tell(&mut inside);
    }

    /// Count a connection through both transfers between a seat and a
    /// worker (#339). Neither holds it visibly for the entire handoff.
    /// The shutdown monitor calls this under the admission lock.
    pub(super) fn is_empty(&self) -> bool { self.open.load(ORDER) == 0 }

    // End the oldest replies here until the rest fit. Another worker may have
    // made room already, so look at the count again under the lock (#396,
    // spec/vigil/make_room.vigil).
    fn shed(&self) {
        let mut inside = self.inside.lock().unwrap();
        while self.unsent.load(ORDER) > self.rules.unsent as u64 {
            let mut oldest: Option<(usize, u64, u64)> = None;
            for (index, seat) in inside.seats.iter().enumerate() {
                let Some(guest) = &seat.guest else { continue; };
                let bytes = guest.upload.as_ref().map_or(0, |it| it.unsent) as u64;
                if bytes == 0 { continue; }
                if oldest.is_none_or(|(_, least, _)| guest.deadline < least) { oldest = Some((index, guest.deadline, bytes)); }
            }
            let Some((index, _, bytes)) = oldest else { return; };
            if let Some(guest) = &mut inside.seats[index].guest {
                guest.finish();
                // Its bytes are as good as gone. Do not end another for them.
                if let Some(upload) = &mut guest.upload { upload.unsent = 0; }
                self.unsent.fetch_sub(bytes, ORDER);
            }
        }
    }

    /// The grace period is over. Send every unfinished body to a worker,
    /// which will find it cancelled. Returns whether one is still here.
    pub(super) fn cancel(&self) -> bool {
        let mut inside = self.inside.lock().unwrap();
        let mut left = false;
        for seat in &mut inside.seats {
            let Some(guest) = &mut seat.guest else { continue; };
            if guest.upload.is_none() { continue; }
            left = true;
            guest.finish();
        }
        left
    }

    /// Drop every connection that waits here.
    pub(super) fn clear(&self) {
        let mut inside = self.inside.lock().unwrap();
        inside.held = None;
        for index in 0..inside.seats.len() { drop(inside.evict(index)); }
    }

    /// One round of the keeper: do what is due, then wait at most `left`
    /// for the next deadline or for news. `report` hears of each head that
    /// ended here, without the lock.
    pub(super) fn keep(&self, listener: &TcpListener, left: Option<Duration>, report: &dyn Fn(ExchangeOutcome)) {
        self.settle(report);
        let large = self.give_back();
        let mut inside = self.inside.lock().unwrap();
        if !inside.news {
            let now = self.now();
            let had_guests = inside.seated != 0;
            let wake = self.tend(&mut inside, listener, now);
            // Report first. The next round waits.
            if inside.expired != 0 { return; }
            // If we retired the last guest, nobody else need wake the
            // monitor (#338). Recheck active slots once. Returning on
            // every empty round would spin while a handler uses its grace.
            if had_guests && inside.seated == 0 && (inside.stopping || self.preparing.load(ORDER)) {
                return;
            }
            let wake = wake.min(large);
            inside.wake = wake;
            let pause = Duration::from_nanos(wake.saturating_sub(now));
            let pause = match left { Some(left) => pause.min(left), None => pause };
            // A new arrival has a later deadline than most, so the keeper
            // seldom needs to hear of one.
            inside = self.changed.wait_timeout(inside, pause.min(Duration::from_secs(3600))).unwrap().0;
        }
        inside.news = false;
    }

    fn let_go(&self) {
        // The keeper sleeps until its next deadline, so tell it of the first.
        // Later ones must not move the time. Steady uploads would then keep
        // every block that was ever freed (#4).
        if self.large.compare_exchange(0, self.now(), ORDER, ORDER).is_ok() { self.notify(); }
    }

    // Freed large blocks stay with the process for the next request, up to
    // about 400 MiB. Return them now and then (#257). Any thread may do so.
    // This one serves nobody and holds no lock here. Returns when to look
    // again.
    fn give_back(&self) -> u64 {
        let first = self.large.load(ORDER);
        if first == 0 { return NEVER; }
        let due = first.saturating_add(LARGE_REST_NANOS);
        if self.now() < due { return due; }
        // Clear the time before the blocks go. A worker that lets go from
        // here on sees 0 and tells us again.
        self.large.store(0, ORDER);
        #[cfg(feature = "contracts")]
        std::alloc::release_kept();
        NEVER
    }

    pub(super) fn settle(&self, report: &dyn Fn(ExchangeOutcome)) {
        let (expired, cancelled) = {
            let mut inside = self.inside.lock().unwrap();
            (std::mem::take(&mut inside.expired), std::mem::take(&mut inside.cancelled))
        };
        for _ in 0..expired { report(ExchangeOutcome::HeaderTimeout); }
        for _ in 0..cancelled { report(ExchangeOutcome::Cancelled); }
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
            let turn = inside.seats[index].turn;
            let Some(guest) = &mut inside.seats[index].guest else { continue; };
            if guest.deadline <= now {
                if guest.closing {
                    drop(inside.evict(index));
                    self.open.fetch_sub(1, ORDER);
                    continue;
                }
                if guest.upload.as_ref().is_some_and(|it| matches!(it.stage, Stage::Reply(_))) {
                    // It cannot be written to. Closing the other side wakes a
                    // worker, which reports the timeout.
                    guest.over = true;
                    guest.deadline = NEVER;
                    let _ = guest.socket.shutdown(Shutdown::Read);
                    self.watch(guest.socket.as_raw_fd(), token(index, turn), EPOLLIN | EPOLLRDHUP | EPOLLONESHOT, true);
                    continue;
                }
                // Bytes in time are a request, however long they wait for a worker.
                if readable(&guest.socket, 0) { guest.deadline = NEVER; guest.since = NEVER; }
                else if guest.upload.is_some() {
                    // Only a worker can end it. If output stands in its way,
                    // force it the next time.
                    if guest.over {
                        let _ = guest.socket.shutdown(Shutdown::Read);
                        guest.deadline = NEVER;
                    } else {
                        guest.over = true;
                        guest.deadline = now.saturating_add(nanos(self.rules.drain_timeout));
                        self.watch(guest.socket.as_raw_fd(), token(index, turn), EPOLLIN | EPOLLOUT | EPOLLRDHUP | EPOLLONESHOT, true);
                    }
                } else {
                    let begun = !guest.kept.is_empty();
                    self.close(guest, now);
                    wake = wake.min(guest.deadline);
                    if begun { inside.expired += 1; }
                    continue;
                }
            }
            wake = wake.min(guest.deadline);
        }
        if inside.deaf && !inside.stopping && !self.stuck(inside) {
            inside.deaf = false;
            self.expect(listener);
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
        let moved = self.moved.load(ORDER);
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
            let until = since.saturating_add(patience(moved, since, now) * MILLI);
            if now < until { return soon.min(until); }
            let Some(guest) = &mut inside.seats[index].guest else { return soon; };
            // Its next request is here. It waits for a worker, not we for it.
            if readable(&guest.socket, 0) { guest.since = NEVER; continue; }
            self.close(guest, now);
            return soon.min(guest.deadline);
        }
    }
}

fn fresh(socket: TcpStream, second: Option<TcpStream>, lease: AddressLease, now: u64) -> Guest {
    Guest {
        socket: Link::Bare(socket), second, lease, budget: None, kept: Vec::new(), upload: None, timers: Timers::default(), over: false, late: false, used: 0, began: now, since: now, sat: now,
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
    assert_eq!(patience(0, 40 * ms, 50 * ms), IDLE_MILLIS + GRACE_MILLIS);
    assert_eq!(patience(5000 * ms, 4900 * ms, 5100 * ms - 1), QUIET_MILLIS);
    // #478. A last reply made room while this one was quiet already.
    assert_eq!(patience(5000 * ms, 4900 * ms, 5100 * ms), RETURN_MILLIS);
    assert_eq!(patience(5000 * ms, 5000 * ms, 5100 * ms), RETURN_MILLIS);
    assert_eq!(patience(5000 * ms, 5000 * ms + 1, 5100 * ms), IDLE_MILLIS + GRACE_MILLIS);
}

#[cfg(test)]
#[test]
fn a_dripping_head_gets_its_time_once() {
    use std::io::{Read, Write};
    // One worker, always busy, so a byte of the head waits when its time is up.
    let limit = Duration::from_secs(1);
    let options = super::ServerOptions { workers: 1, header_timeout: limit, ..super::ServerOptions::default() };
    let server = super::Server::bind("127.0.0.1:0", options).unwrap();
    let address = server.listener.local_addr().unwrap();
    let over = AtomicBool::new(false);
    std::thread::scope(|scope| {
        let graceful = server.graceful(Duration::from_secs(5)).unwrap();
        let control = graceful.shutdown_handle();
        scope.spawn(move || graceful.serve(|_| {
            std::thread::sleep(Duration::from_millis(20));
            super::Response::text(200, "ok")
        }).unwrap());
        let over = &over;
        let clients = [(); 3].map(|_| {
            scope.spawn(move || while !over.load(ORDER) {
                let mut client = TcpStream::connect(address).unwrap();
                client.write_all(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n").unwrap();
                let _ = client.read_to_end(&mut Vec::new());
            })
        });
        let mut client = TcpStream::connect(address).unwrap();
        client.set_read_timeout(Some(Duration::from_millis(5))).unwrap();
        client.write_all(b"GET / HTTP/1.1\r\nX: ").unwrap();
        let start = Instant::now();
        while start.elapsed() < 3 * limit {
            if client.write_all(b"x").is_err() { break; }
            match client.read(&mut [0; 64]) {
                Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::TimedOut) => {}
                _ => break,
            }
        }
        let took = start.elapsed();
        over.store(true, ORDER);
        // A client may have passed its loop check but not connected yet.
        // Keep the listener open until all three finish their current turn.
        let results = clients.map(|client| client.join());
        control.stop().unwrap();
        for result in results { result.unwrap(); }
        assert!(took >= limit && took < limit * 8 / 5, "a head with a limit of {limit:?} lasted {took:?}");
    });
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

#[cfg(test)]
#[test]
fn a_stop_leaves_an_unfinished_body_its_grace_period() {
    use std::io::{Read, Write};
    for finish in [true, false] {
        let metrics = Arc::new(super::ServerMetrics::new());
        let bytes = super::RequestBodyBudget::new(1000);
        let options = super::ServerOptions { workers: 2, body_budget: Some(bytes.clone()), max_body_bytes: 1000,
            observer: Some(metrics.clone()), ..super::ServerOptions::default() };
        let server = super::Server::bind("127.0.0.1:0", options).unwrap();
        let address = server.listener.local_addr().unwrap();
        std::thread::scope(|scope| {
            let graceful = server.graceful(Duration::from_millis(600)).unwrap();
            let control = graceful.shutdown_handle();
            let run = scope.spawn(move || graceful.serve(|request| {
                super::Response::text(200, &format!("{} bytes", request.body.len()))
            }).unwrap());
            // More of them than workers.
            let mut clients = Vec::new();
            for _ in 0..5 {
                let mut client = TcpStream::connect(address).unwrap();
                client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                client.write_all(b"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 200\r\n\r\nhalf").unwrap();
                clients.push(client);
            }
            std::thread::sleep(Duration::from_millis(300));
            assert_eq!(bytes.available(), 0);
            let started = Instant::now();
            control.stop().unwrap();
            std::thread::sleep(Duration::from_millis(200));
            for mut client in clients {
                if finish { client.write_all(&[b'x'; 196]).unwrap(); }
                let mut reply = Vec::new();
                let _ = client.read_to_end(&mut reply);
                let reply = String::from_utf8(reply).unwrap();
                if finish { assert!(reply.ends_with("200 bytes") && reply.contains("Connection: close"), "{reply}"); }
                else { assert_eq!(reply, ""); }
            }
            let result = run.join().unwrap();
            assert_eq!(result, if finish { super::ShutdownResult::Drained } else { super::ShutdownResult::TimedOut });
            assert!(started.elapsed() < Duration::from_millis(1500), "{:?}", started.elapsed());
        });
        assert_eq!(bytes.available(), 1000);
        let outcome = if finish { ExchangeOutcome::Completed } else { ExchangeOutcome::Cancelled };
        for each in ExchangeOutcome::ALL { assert_eq!(metrics.count(each), if each == outcome { 5 } else { 0 }, "{each:?}"); }
    }
}

#[cfg(test)]
#[test]
fn a_client_waits_outside_while_nobody_can_make_room() {
    use std::io::{Read, Write};
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let address = listener.local_addr().unwrap();
    // Whether the connection that finishes its request closes or stays.
    for close in ["", "Connection: close\r\n"] {
        std::thread::scope(|scope| {
            let options = super::ServerOptions { workers: 1, max_connections: 1, ..super::ServerOptions::default() };
            let graceful = super::GracefulServer::from_listener(listener.try_clone().unwrap(), options,
                Duration::from_secs(5)).unwrap();
            let control = graceful.shutdown_handle();
            let run = scope.spawn(move || graceful.serve(|_| super::Response::text(200, "ok")).unwrap());
            let connect = |bytes: &str| {
                let mut client = TcpStream::connect(address).unwrap();
                client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                client.write_all(bytes.as_bytes()).unwrap();
                std::thread::sleep(Duration::from_millis(200));
                client
            };
            let get = "GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n";
            let post = format!("POST / HTTP/1.1\r\nHost: x\r\n{close}Content-Length: 3\r\n\r\na");
            let mut first = connect(&post);
            let mut second = connect(get);
            first.write_all(b"bc").unwrap();
            for client in [&mut first, &mut second] {
                let mut reply = Vec::new();
                client.read_to_end(&mut reply).unwrap();
                assert!(reply.starts_with(b"HTTP/1.1 200 "), "{:?}", String::from_utf8_lossy(&reply));
            }
            // A stop does not take the client that waits. It is still there
            // for whoever accepts next.
            let mut first = connect(&post);
            let _second = connect(get);
            control.stop().unwrap();
            first.write_all(b"bc").unwrap();
            first.read_to_end(&mut Vec::new()).unwrap();
            assert!(run.join().unwrap() == super::ShutdownResult::Drained);
        });
        let (mut left, _) = listener.accept().unwrap();
        let mut start = [0; 4];
        left.set_nonblocking(false).unwrap();
        left.read_exact(&mut start).unwrap();
        assert_eq!(&start, b"GET ");
    }
}

#[cfg(test)]
#[test]
fn a_reply_nobody_reads_ends_on_time() {
    use std::io::{Read, Write};
    // The deadline ends it, the client reads it after a stop, or the end of
    // the grace period cancels it.
    for expected in [ExchangeOutcome::ResponseTimeout, ExchangeOutcome::Completed, ExchangeOutcome::Cancelled] {
        let metrics = Arc::new(super::ServerMetrics::new());
        let late = expected == ExchangeOutcome::ResponseTimeout;
        let options = super::ServerOptions { workers: 2, observer: Some(metrics.clone()),
            write_timeout: Duration::from_millis(if late { 500 } else { 20_000 }), ..super::ServerOptions::default() };
        let server = super::Server::bind("127.0.0.1:0", options).unwrap();
        let address = server.listener.local_addr().unwrap();
        std::thread::scope(|scope| {
            let graceful = server.graceful(Duration::from_secs(1)).unwrap();
            let control = graceful.shutdown_handle();
            let run = scope.spawn(move || graceful.serve(|request| {
                super::Response::new(200, vec![b'x'; if request.path() == "/" { 16 << 20 } else { 1 }])
            }).unwrap());
            let mut clients = Vec::new();
            for _ in 0..5 {
                let mut client = TcpStream::connect(address).unwrap();
                client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
                client.write_all(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n").unwrap();
                clients.push(client);
            }
            std::thread::sleep(Duration::from_millis(250));
            // Both workers are free for others.
            let mut other = TcpStream::connect(address).unwrap();
            other.set_read_timeout(Some(Duration::from_millis(200))).unwrap();
            other.write_all(b"GET /small HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n").unwrap();
            assert!(other.read(&mut [0; 512]).unwrap() > 0);
            if late {
                std::thread::sleep(Duration::from_millis(700));
                assert_eq!(metrics.count(expected), 5);
            }
            let started = Instant::now();
            control.stop().unwrap();
            if expected == ExchangeOutcome::Cancelled { std::thread::sleep(Duration::from_millis(1300)); }
            for mut client in clients {
                let mut reply = Vec::new();
                let ended = client.read_to_end(&mut reply);
                let whole = reply.len() > 16 << 20;
                // A reply that we gave up on ends with a reset (#436, spec/TEARDOWN.md).
                let reset = ended.is_err_and(|error| error.kind() == io::ErrorKind::ConnectionReset);
                assert_eq!(reset, !whole, "{expected:?} after {} bytes", reply.len());
                assert_eq!(whole, expected == ExchangeOutcome::Completed, "{} bytes", reply.len());
            }
            let result = run.join().unwrap();
            assert_eq!(result == super::ShutdownResult::TimedOut, expected == ExchangeOutcome::Cancelled);
            assert!(started.elapsed() < Duration::from_secs(3), "{:?}", started.elapsed());
        });
        assert_eq!(metrics.count(expected), if expected == ExchangeOutcome::Completed { 6 } else { 5 });
    }
}

// Ends a connection that starts to wait for its next request while its socket
// has other timeouts than we believe. Its client sees that.
#[cfg(test)]
fn compare_timeouts(guest: &Guest) {
    if guest.used == 0 || guest.upload.is_some() || !guest.kept.is_empty() { return; }
    for (believed, real) in [(guest.timers.read, guest.socket.read_timeout()), (guest.timers.write, guest.socket.write_timeout())] {
        let real = real.unwrap().map_or(0, nanos);
        // The kernel rounds up to its own clock tick. A wait that ended early
        // leaves a shorter last one, so PROMPT_NANOS is only the longest.
        if believed == 0 || believed > PROMPT_NANOS || !(believed..believed + 10 * MILLI).contains(&real) {
            eprintln!("believed {believed}, but the timeout is {real}");
            guest.socket.shutdown(Shutdown::Both).unwrap();
        }
    }
}

#[cfg(test)]
#[test]
fn a_waiting_connection_keeps_the_timeouts_it_has() {
    use std::io::{Read, Write};
    let options = super::ServerOptions { workers: 3, ..super::ServerOptions::default() };
    let server = super::Server::bind("127.0.0.1:0", options).unwrap();
    let address = server.listener.local_addr().unwrap();
    // Checked at the end. A failure in the scope would leave the server running.
    let mut found = Vec::new();
    std::thread::scope(|scope| {
        let graceful = server.graceful(Duration::from_secs(1)).unwrap();
        let control = graceful.shutdown_handle();
        let run = scope.spawn(move || graceful.serve(|request| {
            super::Response::text(200, &format!("{}.", request.body.len()))
        }).unwrap());
        let mut client = TcpStream::connect(address).unwrap();
        client.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
        let get = "GET / HTTP/1.1\r\nHost: x\r\n\r\n";
        let post = "POST / HTTP/1.1\r\nHost: x\r\n";
        let visits: [&[&str]; 6] = [
            &[get],
            &[get],
            // An upload and a 100 set timeouts of their own.
            &[&format!("{post}Content-Length: 4\r\n\r\nab"), "cd"],
            &[&format!("{post}Content-Length: 4\r\nExpect: 100-continue\r\n\r\n"), "abcd"],
            &[&format!("{post}Transfer-Encoding: chunked\r\n\r\n4\r\nab"), "cd\r\n0\r\n\r\n"],
            &[get],
        ];
        for pieces in visits {
            let mut sent = true;
            for piece in pieces {
                sent &= client.write_all(piece.as_bytes()).is_ok();
                std::thread::sleep(Duration::from_millis(20));
            }
            found.push((pieces.concat(), sent && client.read(&mut [0; 1024]).is_ok_and(|size| size > 0)));
            // A worker leaves after 100 ms.
            std::thread::sleep(Duration::from_millis(250));
        }
        drop(client);
        control.stop().unwrap();
        run.join().unwrap();
    });
    for (request, answered) in found { assert!(answered, "closed before {request:?}"); }
}

#[cfg(test)]
#[test]
fn large_blocks_go_back_now_and_then() {
    let options = super::ServerOptions::default();
    let server = super::Server::bind("127.0.0.1:0", options).unwrap();
    let room = Room::new(server.rules(), false).unwrap();
    let news = || std::mem::take(&mut room.inside.lock().unwrap().news);
    let visit = |bytes| room.script(&server.listener, 1, None).handles(bytes);
    visit(LARGE_BYTES - 1);
    assert_eq!((room.give_back(), news()), (NEVER, false));
    // Only the first tells the keeper and sets the time.
    visit(LARGE_BYTES);
    let first = room.give_back();
    assert!(first != NEVER && news());
    visit(LARGE_BYTES);
    let due = room.give_back();
    assert!(due == first && !news());
    std::thread::sleep(Duration::from_nanos(due.saturating_sub(room.now())));
    assert_eq!((room.give_back(), room.large.load(ORDER)), (NEVER, 0));
    // A visit can go on after the message has gone.
    let slot = room.script(&server.listener, 1, None);
    slot.handles(LARGE_BYTES);
    assert_eq!(room.give_back(), NEVER);
    slot.freed();
    let due = room.give_back();
    assert!(due != NEVER && news());
    slot.freed();
    drop(slot);
    assert!(room.give_back() == due && !news());
}

// #436. Time runs out while the transport takes one exact byte of a reply. A
// reply that is whole by then ends in order. One byte less is given up.
#[cfg(test)]
#[test]
fn a_reply_that_is_out_in_time_is_not_cut() {
    use super::{Response, ServerTransport, TimedRead};
    use std::io::{Read, Write};

    struct Slow<'a> { input: &'a [u8], sent: &'a Cell<usize>, until: usize, cut: &'a Cell<bool> }
    impl Read for Slow<'_> {
        fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.input.read(bytes) }
    }
    impl Write for Slow<'_> {
        // Short writes, and the last of them stops at `until`.
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            let before = self.sent.get();
            let count = bytes.len().min(700).min(if before < self.until { self.until - before } else { usize::MAX });
            self.sent.set(before + count);
            if before + count == self.until { std::thread::sleep(Duration::from_millis(60)); }
            Ok(count)
        }
        fn flush(&mut self) -> io::Result<()> { Ok(()) }
    }
    impl TimedRead for Slow<'_> { fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) } }
    impl ServerTransport for Slow<'_> {
        fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
        fn abandon(&mut self) { self.cut.set(true); }
    }

    // A function, because native Rattle gives the closure one lifetime.
    fn never(_: &Slow<'_>, _: u32) -> bool { false }
    fn pieces(length: Option<usize>) -> Response {
        let mut left = 3;
        Response::pieces(200, length, move |piece| { left -= 1; piece.resize(1000, b'x'); Ok(left > 0) })
    }
    fn stream(length: Option<usize>) -> Response {
        Response::stream(200, length, |body| { for _ in 0..3 { body.write(&[b'x'; 1000])?; } Ok(()) })
    }
    fn file(chunked: bool) -> Response {
        let file = std::fs::File::open("/proc/self/exe").unwrap();
        let mut response = Response::file(200, file, 0, 3000);
        if chunked { response.trailers.push(("X-End".to_owned(), b"1".to_vec())); }
        response
    }
    fn duplex() -> Response {
        Response::duplex(200, |both| { both.drain()?; for _ in 0..3 { both.write(&[b'x'; 1000])?; } Ok(()) })
    }
    let replies: [(&str, &str, fn() -> Response); 11] = [
        ("small", "GET", || Response::text(200, "hello")),
        ("large", "GET", || Response::new(200, vec![b'x'; 3000])),
        ("empty", "GET", || Response::new(204, Vec::new())),
        ("head", "HEAD", || Response::text(200, "hello")),
        ("pieces", "GET", || pieces(Some(3000))),
        ("chunked pieces", "GET", || pieces(None)),
        ("stream", "GET", || stream(Some(3000))),
        ("chunked stream", "GET", || stream(None)),
        ("file", "GET", || file(false)),
        ("chunked file", "GET", || file(true)),
        ("duplex", "POST", duplex),
    ];
    let queue = super::Server::bind("127.0.0.1:0", super::ServerOptions::default()).unwrap();
    for (name, method, reply) in replies {
        let length = if method == "POST" { "Content-Length: 2\r\n\r\nab" } else { "\r\n" };
        let input = format!("{method} / HTTP/1.1\r\nHost: x\r\nConnection: TE, close\r\nTE: trailers\r\n{length}");
        // With a slot the reply could wait for its client. Without one it cannot.
        for slot in [true, false] {
            let run = |until: usize| {
                let (sent, cut) = (Cell::new(0), Cell::new(false));
                let server = super::ServerProtocol::new(super::ServerOptions {
                    write_timeout: Duration::from_millis(50), ..super::ServerOptions::default() }).unwrap();
                let transport = Slow { input: input.as_bytes(), sent: &sent, until, cut: &cut };
                let mut reader = BufReader::new(transport);
                let room = Room::new(queue.rules(), false).unwrap();
                let slot = slot.then(|| room.script(&queue.listener, 1, None));
                let idle: Option<Idle<'_, Slow<'_>>> = match &slot { Some(slot) => Some((slot, &never)), None => None };
                let _ = server.session(&mut reader, false, super::Capture::Full, &mut |_, _, _, _| Some(reply()), None, idle);
                (sent.get(), cut.get())
            };
            let (size, cut) = run(usize::MAX);
            assert!(!cut && size > 60, "{name}: {size} bytes");
            assert!(run(size) == (size, false), "cut at the wrong byte, {name}: a whole reply was cut, slot {slot}");
            assert!(run(size - 1) == (size - 1, true), "cut at the wrong byte, {name}: a short reply was not cut, slot {slot}");
        }
    }
}
