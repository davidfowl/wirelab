//! Graceful stop on Linux. See spec/SHUTDOWN.md for admission and expiry.
#[cfg(not(feature = "contracts"))]
use super::outbound;
use super::{outcomes, ListenerOutcome};
use super::{phase::{self, Budget}, room::{Guest, Link, Room}, Endpoints, Visit, Request, RequestBody, Response, Server, ServerOptions, ServerProtocol};
use std::io;
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, OwnedFd};
use std::sync::{Arc, Condvar, Mutex, atomic::AtomicBool};
use std::time::Duration;

#[derive(Debug, PartialEq, Eq)]
pub enum ShutdownResult { Drained, TimedOut }

pub struct GracefulServer {
    server: Server,
    control: ShutdownHandle,
}

#[derive(Clone)]
pub struct ShutdownHandle {
    shared: Arc<Shared>,
}

struct Shared {
    state: Mutex<State>,
    // Only set while holding state. A body read can sample the same
    // sticky signal without taking the listener lock on each refill.
    expired: AtomicBool,
    changed: Condvar,
    preparation: Option<Duration>,
    // Quiet connections. The room has a lock of its own. Never hold both.
    room: Room,
}

struct State {
    listener: Option<TcpStream>,
    slots: Vec<Option<Peer>>,
    workers: usize,
    grace: Duration,
    preparing: Option<Budget>,
    stopped: Option<Budget>,
}

struct Peer {
    socket: TcpStream,
    active: bool,
}

impl State {
    // The grace period measures connection retirement. A worker without a
    // connection is still joined, but has no exchange to cancel (#82).
    fn retire(&mut self, index: usize, expired: &AtomicBool) {
        if self.slots[index].take().is_some()
            && self.stopped.as_ref().is_some_and(|budget| budget.remaining() == 0)
        {
            // A late last worker can take the lock before the monitor.
            // Preserve the result even when it leaves no occupied slots.
            expired.store(true, phase::ORDER);
        }
    }

    fn interrupt(&self, expired: bool) {
        for peer in self.slots.iter().flatten() {
            let how = match outbound::shutdown_action(peer.active, expired) {
                0 => Shutdown::Read,
                1 => continue,
                _ => Shutdown::Both,
            };
            let _ = peer.socket.shutdown(how);
        }
    }
}

impl Server {
    /// Consume the listener. Each connection needs one extra socket
    /// descriptor so the coordinator can interrupt a blocked read or write.
    pub fn graceful(self, grace: Duration) -> io::Result<GracefulServer> {
        outcomes::startup(self.protocol.options.observer.clone(), GracefulServer::new(self, grace, false, None))
    }
}

// Linux x86-64. The native toolchain supplies checked syscall wrappers.
// The rustc compatibility build calls the same operations through libc.
const F_GETFL: u32 = 3;
const O_NONBLOCK: isize = 0o4000;
const POLLIN: u8 = 1;
// The high byte of 0x2000.
const POLLRDHUP: u8 = 0x20;

#[cfg(feature = "contracts")]
use std::os::linux;

#[cfg(not(feature = "contracts"))]
pub(super) mod linux;

// spec/TEARDOWN.md, "What if we give up on a reply?" (#436). An ordinary close
// leaves unsent bytes in the kernel for minutes, and the client hears nothing.
// On Linux a connect to no family ends the connection with a reset and frees
// them. The standard library has no stable way to ask for that.
pub(super) fn reset(socket: &TcpStream) {
    let _ = linux::connect(socket.as_raw_fd() as u32, Some(&[0u8; 16]), 16);
}

/// Wait for input, an end or an error on one descriptor.
pub(super) fn poll_read(fd: i32, millis: u32) -> isize {
    let [a, b, c, d] = fd.to_le_bytes();
    let mut entry = [a, b, c, d, POLLIN, 0, 0, 0];
    #[cfg(feature = "contracts")]
    let result = linux::poll(&mut entry, 1, millis);
    #[cfg(not(feature = "contracts"))]
    let result = linux::wait(&mut entry, millis);
    result
}

/// Whether the peer of a socket has stopped sending or is gone. Bytes that it sent
/// before that do not hide it.
pub(super) fn left(fd: i32) -> bool {
    let [a, b, c, d] = fd.to_le_bytes();
    let mut entry = [a, b, c, d, 0, POLLRDHUP, 0, 0];
    #[cfg(feature = "contracts")]
    let result = linux::poll(&mut entry, 1, 0);
    #[cfg(not(feature = "contracts"))]
    let result = linux::wait(&mut entry, 0);
    result > 0
}

/// Wait for input, an end or an error on either of two descriptors.
pub(super) fn poll_either(first: i32, second: i32, millis: u32) -> isize {
    let [a, b, c, d] = first.to_le_bytes();
    let [e, f, g, h] = second.to_le_bytes();
    let mut entries = [a, b, c, d, POLLIN, 0, 0, 0, e, f, g, h, POLLIN, 0, 0, 0];
    #[cfg(feature = "contracts")]
    let result = linux::poll(&mut entries, 2, millis);
    #[cfg(not(feature = "contracts"))]
    let result = linux::wait(&mut entries, millis);
    result
}

/// std asks for 128 waiting clients. A burst of reconnects overflows that,
/// and each client turned away retries only after a second. The kernel caps
/// this at net.core.somaxconn.
pub(super) fn lengthen_queue(listener: &TcpListener) {
    linux::listen(listener.as_raw_fd() as u32, 4096);
}

/// Whether bytes, an end or an error come within so many milliseconds.
pub(super) fn unread(socket: &TcpStream, millis: u32) -> io::Result<bool> {
    let result = poll_read(socket.as_raw_fd(), millis);
    if result >= 0 { return Ok(result > 0); }
    Err(os_error(result))
}

/// The error of a system call that has just failed.
pub(super) fn os_error(result: isize) -> io::Error {
    #[cfg(feature = "contracts")]
    return io::Error::from_raw_os_error(-(result as i32));
    #[cfg(not(feature = "contracts"))]
    { let _ = result; io::Error::last_os_error() }
}

impl GracefulServer {
    /// Take a dedicated duplicate of a supervisor's listening TCP socket.
    /// The host must keep it nonblocking for the lifetime of every generation.
    /// Neither file status flags nor the shared accept queue are reset on stop.
    pub fn from_listener(listener: TcpListener, options: ServerOptions, grace: Duration) -> io::Result<Self> {
        Self::inherited(listener, options, grace, None)
    }

    /// Like from_listener, with a separate, bounded interval during which
    /// the host can hand back the accept queue before closing head admission.
    pub fn with_preparation(listener: TcpListener, options: ServerOptions, grace: Duration,
                            interval: Duration) -> io::Result<Self> {
        Self::inherited(listener, options, grace, Some(interval))
    }

    fn inherited(listener: TcpListener, options: ServerOptions, grace: Duration,
                 preparation: Option<Duration>) -> io::Result<Self> {
        outcomes::startup(options.observer.clone(), Self::adopt(listener, options, grace, preparation))
    }

    fn adopt(listener: TcpListener, options: ServerOptions, grace: Duration,
             preparation: Option<Duration>) -> io::Result<Self> {
        if preparation.is_some_and(|interval| interval.is_zero() || interval.as_nanos() > u64::MAX as u128) {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let flags = linux::fcntl_getfl(listener.as_raw_fd() as u32, F_GETFL);
        if flags < 0 || flags & O_NONBLOCK == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "expected a nonblocking listener"));
        }
        let protocol = ServerProtocol::new(options)?;
        let lease = protocol.reserve_listener()?;
        Self::new(Server::new(listener, protocol, lease), grace, true, preparation)
    }

    fn new(server: Server, grace: Duration, inherited: bool, preparation: Option<Duration>) -> io::Result<Self> {
        if grace.is_zero() || grace.as_nanos() > u64::MAX as u128 {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        // shutdown(SHUT_RD) discards a Linux listener's queue, including
        // the supervisor's copy. Reserve this wakeup for a private bind.
        let listener = if inherited { None } else {
            Some(TcpStream::from(OwnedFd::from(server.listener.try_clone()?)))
        };
        if !inherited { server.listener.set_nonblocking(true)?; }
        let mut slots = Vec::new();
        let workers = server.protocol.options.workers;
        for _ in 0..workers { slots.push(None); }
        let state = State {
            listener, slots, workers,
            grace, preparing: None, stopped: None,
        };
        let room = Room::new(server.rules(), preparation.is_some())?;
        let shared = Arc::new(Shared {
            state: Mutex::new(state), expired: AtomicBool::new(false),
            changed: Condvar::new(), preparation, room,
        });
        Ok(GracefulServer { server, control: ShutdownHandle { shared } })
    }
}

impl ShutdownHandle {
    /// Give back the queue once. A racing accept belongs to this generation
    /// if it won the lock. Without an interval this requests ordinary stop.
    /// False means there is no preparation window.
    pub fn prepare(&self) -> io::Result<bool> {
        let Some(interval) = self.shared.preparation else {
            self.stop()?;
            return Ok(false);
        };
        {
            let mut state = self.shared.state.lock().unwrap();
            if state.stopped.is_some() || state.workers == 0 { return Ok(false); }
            if state.preparing.is_some() { return Ok(true); }
            state.preparing = Some(Budget::start(interval));
            self.shared.room.close_queue();
        }
        self.shared.room.notify();
        Ok(true)
    }

    /// Wait for actual stop, including automatic retirement after preparation.
    /// False means the server exited without a stop signal.
    pub fn wait_stopping(&self) -> bool {
        let state = self.shared.state.lock().unwrap();
        let state = self.shared.changed.wait_while(state, |s| s.stopped.is_none() && s.workers != 0).unwrap();
        state.stopped.is_some()
    }

    /// Close admission once. Repeated calls cannot renew the grace period.
    pub fn stop(&self) -> io::Result<()> {
        {
            let mut state = self.shared.state.lock().unwrap();
            if state.stopped.is_none() && state.workers != 0 {
                let start = Budget::start(state.grace);
                if let Some(listener) = &state.listener { listener.shutdown(Shutdown::Read)?; }
                state.listener = None;
                state.stopped = Some(start);
                state.interrupt(false);
                self.shared.changed.notify_all();
            }
        }
        self.shared.room.stop();
        Ok(())
    }

    pub fn is_stopping(&self) -> bool {
        self.shared.state.lock().unwrap().stopped.is_some()
    }

    pub fn is_cancelled(&self) -> bool {
        self.shared.expired.load(phase::ORDER)
    }

    /// A cooperative application can wait for expiry on a blocked operation.
    /// Returns false if all workers have already finished.
    pub fn wait_cancelled(&self) -> bool {
        let state = self.shared.state.lock().unwrap();
        let _guard = self.shared.changed.wait_while(state, |s| !self.is_cancelled() && s.workers != 0).unwrap();
        self.is_cancelled()
    }
}

pub(super) struct Worker<'a> {
    control: &'a ShutdownHandle,
    index: usize,
}

impl Worker<'_> {
    pub(super) fn stopping(&self) -> bool { self.control.is_stopping() }

    pub(super) fn cancellation(&self) -> &AtomicBool { &self.control.shared.expired }

    pub(super) fn cancelled(&self) -> bool { self.control.is_cancelled() }

    // Stop and head admission must agree on which side of the gate this
    // exchange belongs to, even when its whole head is already buffered.
    pub(super) fn phase(&self, active: bool) -> Option<()> {
        let mut state = self.control.shared.state.lock().unwrap();
        // A late monitor cannot extend the window for head admission.
        if state.stopped.is_some() || state.preparing.as_ref().is_some_and(|b| b.remaining() == 0) {
            return None;
        }
        state.slots[self.index].as_mut()?.active = active;
        Some(())
    }

    // The same lock as stop covers the check and the nonblocking accept, so
    // a stop leaves every later client to the next generation.
    fn accept(&self, listener: &TcpListener) -> Option<super::room::Accepted> {
        let state = self.control.shared.state.lock().unwrap();
        if state.preparing.is_some() || state.stopped.is_some() { return None; }
        Some(listener.accept())
    }

    // Returns the connection if it waits for its next request.
    fn serve(&self, mut guest: Guest, server: &Server,
             drive: &impl Fn(Visit<'_>) -> Option<Link>) -> Option<Guest> {
        let shared = &self.control.shared;
        let slot = guest.slot(&shared.room, self.index, &server.listener);
        let (mut socket, mut record) = guest.split();
        {
            let mut state = shared.state.lock().unwrap();
            // An admitted body goes on after a stop.
            let active = slot.uploading();
            if state.stopped.is_none() || active {
                state.slots[self.index] = Some(Peer { socket: record.second().take()?, active });
            }
        }
        if record.second().is_some() {
            if slot.begun() { server.protocol.report(super::ExchangeOutcome::Cancelled); }
            phase::finish_output(&mut socket, server.protocol.options.drain_timeout);
            return None;
        }
        let waiting = drive(Visit { socket, slot: Some(&slot) });
        let mut state = shared.state.lock().unwrap();
        let Some(socket) = waiting else {
            state.retire(self.index, &shared.expired);
            return None;
        };
        let Some(peer) = state.slots[self.index].take() else { return None; };
        *record.second() = Some(peer.socket);
        Some(record.join(socket, &slot))
    }

    fn run(&self, server: &Server, drive: impl Fn(Visit<'_>) -> Option<Link>) {
        self.control.shared.room.work(self.index, &server.listener, &server.addresses, true,
            &|| self.accept(&server.listener), &|guest| self.serve(guest, server, &drive));
    }
}

impl Drop for Worker<'_> {
    fn drop(&mut self) {
        let shared = &self.control.shared;
        {
            let mut state = shared.state.lock().unwrap();
            state.retire(self.index, &shared.expired);
            state.workers -= 1;
            shared.changed.notify_all();
        }
        shared.room.notify();
    }
}

impl GracefulServer {
    pub fn shutdown_handle(&self) -> ShutdownHandle { self.control.clone() }

    pub fn serve(self, handler: impl Fn(Request) -> Response + Sync) -> io::Result<ShutdownResult> {
        self.run(|server, guest, worker| server.drive(guest, true, |request, _| handler(request), Some(worker)).1)
    }

    /// Share the endpoint table across workers. Preparation and stop use the
    /// same head-admission gate for buffered and streaming endpoints.
    pub fn serve_endpoints(self, endpoints: &Endpoints) -> io::Result<ShutdownResult> {
        self.run(|server, guest, worker| server.drive_endpoints(guest, endpoints, Some(worker)).1)
    }

    pub fn serve_streaming(self, handler: impl Fn(Request, &mut RequestBody<'_>) -> Response + Sync)
        -> io::Result<ShutdownResult> {
        self.run(|server, guest, worker| server.drive(guest, false, &handler, Some(worker)).1)
    }

    fn run(self, drive: impl Fn(&Server, Visit<'_>, &Worker<'_>) -> Option<Link> + Sync)
        -> io::Result<ShutdownResult> {
        // A partially launched pool must never own sockets or invoke an
        // application. Construct a counted Worker only after publication.
        let result = phase::start_workers(
            self.server.protocol.options.workers,
            || Ok(std::thread::Builder::new()),
            |index| {
                let worker = Worker { control: &self.control, index };
                worker.run(&self.server, |guest| drive(&self.server, guest, &worker));
            },
            || self.monitor(),
        ).and_then(|ended| ended);
        if result.is_err() {
            // All children have exited. Preserve the original launch error.
            // Drop clears the unused slots and wakes retained control handles.
            let _ = self.control.stop();
        }
        // A retained control handle must not keep the socket bound when
        // the observer learns that this generation finished (#10).
        let observer = self.server.protocol.options.observer.clone();
        drop(self);
        if let Some(observer) = observer {
            observer.listener_ended(match &result {
                Ok(ShutdownResult::Drained) => ListenerOutcome::Drained,
                Ok(ShutdownResult::TimedOut) => ListenerOutcome::TimedOut,
                Err(_) => ListenerOutcome::Failed,
            });
        }
        result
    }

    // The keeper of the room, and the one that ends the grace period.
    fn monitor(&self) -> io::Result<ShutdownResult> {
        let shared = &self.control.shared;
        if let Err(error) = shared.room.open(&self.server.listener) {
            shared.room.ring();
            return Err(error);
        }
        let report = |outcome| self.server.protocol.report(outcome);
        loop {
            let left = {
                let state = shared.state.lock().unwrap();
                match &state.stopped {
                    None if state.workers == 0 => break,
                    None => match &state.preparing {
                        None => None,
                        Some(window) => {
                            let remaining = window.remaining();
                            if remaining == 0 || shared.room.returned_queue() {
                                drop(state);
                                self.control.stop()?;
                                continue;
                            }
                            Some(Duration::from_nanos(remaining))
                        }
                    },
                    Some(budget) => {
                        let left = Duration::from_nanos(budget.remaining());
                        // Sample after stop has closed admission. An earlier snapshot
                        // can miss a request admitted before stop acquired this lock.
                        if shared.room.is_empty() && state.slots.iter().all(|slot| slot.is_none()) { break; }
                        if left.is_zero() {
                            shared.expired.store(true, phase::ORDER);
                            state.interrupt(true);
                            shared.changed.notify_all();
                            break;
                        }
                        Some(left)
                    }
                }
            };
            shared.room.keep(&self.server.listener, left, &report);
        }
        // A worker ends each unfinished body, which returns what it held.
        while shared.room.cancel() && shared.state.lock().unwrap().workers != 0 {
            shared.room.keep(&self.server.listener, Some(Duration::from_millis(100)), &report);
        }
        // The surrounding thread scope still joins every worker.
        shared.room.clear();
        shared.room.ring();
        shared.room.settle(&report);
        Ok(if self.control.is_cancelled() { ShutdownResult::TimedOut } else { ShutdownResult::Drained })
    }
}

// A retained handle must not keep an unused listener bound after drop.
impl Drop for GracefulServer {
    fn drop(&mut self) {
        let mut state = self.control.shared.state.lock().unwrap();
        state.listener = None;
        state.workers = 0;
        self.control.shared.changed.notify_all();
    }
}
