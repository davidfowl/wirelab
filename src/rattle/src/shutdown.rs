//! Graceful stop on Linux. See spec/SHUTDOWN.md for admission and expiry.
#[cfg(not(feature = "contracts"))]
use super::outbound;
use super::{phase::{Budget, Door}, Request, RequestBody, Response, Server, ServerOptions, ServerProtocol};
use std::io;
use std::net::{Shutdown, TcpListener, TcpStream};
use std::os::fd::{AsRawFd, OwnedFd};
use std::sync::{Arc, Condvar, Mutex};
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
    changed: Condvar,
    // Never lock `state` first and then call into the door. A worker that
    // holds a client keeps the door's lock while it shuts down an idle peer.
    door: Door,
    // Only one inherited acceptor polls at a time. It hands the turn
    // back after claiming its slot, before reading from the connection.
    accept_turn: Option<Mutex<()>>,
}

struct State {
    listener: Option<TcpStream>,
    slots: Vec<Option<Peer>>,
    workers: usize,
    grace: Duration,
    stopped: Option<Budget>,
    expired: bool,
}

struct Peer {
    socket: TcpStream,
    active: bool,
}

impl State {
    // The grace period measures connection retirement. An acceptor with
    // no client is still joined, but has no exchange to cancel (#82).
    fn retire(&mut self, index: usize) {
        if self.slots[index].take().is_some()
            && self.stopped.as_ref().is_some_and(|budget| budget.remaining() == 0)
        {
            // A late last worker can take the lock before the monitor.
            // Preserve the result even when it leaves no occupied slots.
            self.expired = true;
        }
    }

    fn interrupt(&self) {
        for peer in self.slots.iter().flatten() {
            let how = match outbound::shutdown_action(peer.active, self.expired) {
                0 => Shutdown::Read,
                1 => continue,
                _ => Shutdown::Both,
            };
            let _ = peer.socket.shutdown(how);
        }
    }
}

impl Server {
    /// Consume the listener. Each occupied slot needs one extra socket
    /// descriptor so the coordinator can interrupt a blocked read or write.
    pub fn graceful(self, grace: Duration) -> io::Result<GracefulServer> {
        GracefulServer::new(self, grace, false)
    }
}

// Linux x86-64. The native toolchain supplies checked syscall wrappers.
// The rustc compatibility build calls the same operations through libc.
const F_GETFL: u32 = 3;
const O_NONBLOCK: isize = 0o4000;
const POLLIN: u8 = 1;
// Polling releases the admission lock so stop never waits for traffic.
// Only the acceptor's join can wait up to this interval on an empty queue.
const STOP_POLL_MS: u32 = 10;

#[cfg(feature = "contracts")]
use std::os::linux;

#[cfg(not(feature = "contracts"))]
mod linux;

fn poll_read(fd: i32, millis: u32) -> isize {
    let [a, b, c, d] = fd.to_le_bytes();
    let mut entry = [a, b, c, d, POLLIN, 0, 0, 0];
    #[cfg(feature = "contracts")]
    let result = linux::poll(&mut entry, 1, millis);
    #[cfg(not(feature = "contracts"))]
    let result = linux::wait(&mut entry, millis);
    result
}

fn wait_listener(listener: &TcpListener) -> bool {
    poll_read(listener.as_raw_fd(), STOP_POLL_MS) >= 0
}

// RFC 9112 §9.5 leaves the idle limit local. Linux SO_RCVTIMEO can
// wake a long blocking read noticeably late (#131). Poll for the first
// byte, then let Phase check the same deadline around the actual read.
pub(super) fn wait_peer(socket: &TcpStream, left: Duration) -> io::Result<bool> {
    // poll uses signed milliseconds. Round up and split very long waits
    // so the high bit can never turn a finite timeout into an infinite one.
    let millis = left.as_nanos().div_ceil(1_000_000).min(i32::MAX as u128) as u32;
    let result = poll_read(socket.as_raw_fd(), millis);
    if result >= 0 { return Ok(result > 0); }
    #[cfg(feature = "contracts")]
    let error = io::Error::from_raw_os_error(-(result as i32));
    #[cfg(not(feature = "contracts"))]
    let error = io::Error::last_os_error();
    Err(error)
}

/// Whether a client is in the accept queue now. Never waits.
pub(super) fn queued(listener: &TcpListener) -> bool { poll_read(listener.as_raw_fd(), 0) > 0 }

impl GracefulServer {
    /// Take a dedicated duplicate of a supervisor's listening TCP socket.
    /// The host must keep it nonblocking for the lifetime of every generation.
    /// Neither file status flags nor the shared accept queue are reset on stop.
    pub fn from_listener(listener: TcpListener, options: ServerOptions, grace: Duration) -> io::Result<Self> {
        let flags = linux::fcntl_getfl(listener.as_raw_fd() as u32, F_GETFL);
        if flags < 0 || flags & O_NONBLOCK == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "expected a nonblocking listener"));
        }
        let protocol = ServerProtocol::new(options)?;
        Self::new(Server::new(listener, protocol), grace, true)
    }

    fn new(server: Server, grace: Duration, inherited: bool) -> io::Result<Self> {
        if grace.is_zero() || grace.as_nanos() > u64::MAX as u128 {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        // shutdown(SHUT_RD) discards a Linux listener's queue, including
        // the supervisor's copy. Reserve this wakeup for a private bind.
        let listener = if inherited { None } else {
            Some(TcpStream::from(OwnedFd::from(server.listener.try_clone()?)))
        };
        let mut slots = Vec::new();
        // One worker more than slots, so one can hold a client at capacity.
        let workers = server.protocol.options.workers + 1;
        for _ in 0..workers { slots.push(None); }
        let state = State {
            listener, slots, workers,
            grace, stopped: None, expired: false,
        };
        let door = Door::new(server.protocol.options.workers);
        let accept_turn = if inherited { Some(Mutex::new(())) } else { None };
        let shared = Arc::new(Shared { state: Mutex::new(state), changed: Condvar::new(), door, accept_turn });
        Ok(GracefulServer { server, control: ShutdownHandle { shared } })
    }
}

impl ShutdownHandle {
    /// Close admission once. Repeated calls cannot renew the grace period.
    pub fn stop(&self) -> io::Result<()> {
        {
            let mut state = self.shared.state.lock().unwrap();
            if state.stopped.is_none() && state.workers != 0 {
                let start = Budget::start(state.grace);
                if let Some(listener) = &state.listener { listener.shutdown(Shutdown::Read)?; }
                state.listener = None;
                state.stopped = Some(start);
                state.interrupt();
                self.shared.changed.notify_all();
            }
        }
        // A worker holding a client without a slot drops it and leaves.
        self.shared.door.wake();
        Ok(())
    }

    pub fn is_stopping(&self) -> bool {
        self.shared.state.lock().unwrap().stopped.is_some()
    }

    pub fn is_cancelled(&self) -> bool {
        self.shared.state.lock().unwrap().expired
    }

    /// A cooperative application can wait for expiry on a blocked operation.
    /// Returns false if all workers have already finished.
    pub fn wait_cancelled(&self) -> bool {
        let state = self.shared.state.lock().unwrap();
        let state = self.shared.changed.wait_while(state, |s| !s.expired && s.workers != 0).unwrap();
        state.expired
    }
}

pub(super) struct Worker<'a> {
    control: &'a ShutdownHandle,
    index: usize,
}

impl Worker<'_> {
    pub(super) fn stopping(&self) -> bool { self.control.is_stopping() }

    pub(super) fn cancelled(&self) -> bool { self.control.is_cancelled() }

    // Stop and head admission must agree on which side of the gate this
    // exchange belongs to, even when its whole head is already buffered.
    pub(super) fn phase(&self, active: bool) -> Option<()> {
        let mut state = self.control.shared.state.lock().unwrap();
        if state.stopped.is_some() { return None; }
        state.slots[self.index].as_mut()?.active = active;
        Some(())
    }

    // Called only by the elected acceptor. Never hold state during poll,
    // a blocking accept, Door::enter, or a handler. The same lock as stop
    // covers the final eligibility check and the nonblocking system call.
    fn accept_inherited(&self, listener: &TcpListener) -> Option<io::Result<(TcpStream, std::net::SocketAddr)>> {
        let shared = &self.control.shared;
        loop {
            let state = shared.state.lock().unwrap();
            if state.stopped.is_some() { return None; }
            if !shared.door.may_accept() {
                let pause = Duration::from_millis(super::phase::IDLE_MILLIS);
                let _ = shared.changed.wait_timeout(state, pause).unwrap();
                continue;
            }
            let accepted = listener.accept();
            drop(state);
            match accepted {
                Ok(pair) => return Some(Ok(pair)),
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    if !wait_listener(listener) { return Some(Err(e)); }
                }
                Err(e) => return Some(Err(e)),
            }
        }
    }

    fn run(&self, server: &Server, buffer: bool, handler: &impl Fn(Request, &mut RequestBody<'_>) -> Response) {
        let shared = &self.control.shared;
        let kick = |index: usize, choose: &dyn Fn() -> bool| {
            let state = shared.state.lock().unwrap();
            if choose() {
                if let Some(peer) = &state.slots[index] { let _ = peer.socket.shutdown(Shutdown::Read); }
            }
        };
        while shared.door.ready(self.index, &|| self.stopping()) {
            let turn = shared.accept_turn.as_ref().map(|gate| gate.lock().unwrap());
            let next = if turn.is_some() {
                let Some(next) = self.accept_inherited(&server.listener) else { break };
                next
            } else {
                server.listener.accept()
            };
            let accepted = next.and_then(|(socket, peer)| {
                let duplicate = socket.try_clone()?;
                Ok((socket, duplicate, peer))
            });
            match accepted {
                Ok((socket, duplicate, peer)) => {
                    let Some(lease) = server.addresses.admit(peer.ip(), &socket) else { continue; };
                    if !shared.door.enter(&kick, &|| self.stopping()) { break; }
                    drop(turn);
                    let admitted = {
                        let mut state = shared.state.lock().unwrap();
                        let open = state.stopped.is_none();
                        if open { state.slots[self.index] = Some(Peer { socket: duplicate, active: false }); }
                        open
                    };
                    if admitted {
                        let _ = server.drive(socket, buffer, handler, Some(self), Some(&shared.door.slot(self.index, &server.listener)));
                        let mut state = shared.state.lock().unwrap();
                        state.retire(self.index);
                        shared.door.clear(self.index);
                    }
                    drop(lease);
                    shared.door.leave(self.index);
                    if shared.accept_turn.is_some() {
                        let _state = shared.state.lock().unwrap();
                        shared.changed.notify_all();
                    }
                    if !admitted { break; }
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    drop(turn);
                    let state = shared.state.lock().unwrap();
                    let _ = shared.changed.wait_timeout_while(state, server.protocol.options.accept_retry_delay,
                        |s| s.stopped.is_none()).unwrap();
                }
            }
        }
    }
}

impl Drop for Worker<'_> {
    fn drop(&mut self) {
        let shared = &self.control.shared;
        let mut state = shared.state.lock().unwrap();
        state.retire(self.index);
        state.workers -= 1;
        shared.changed.notify_all();
    }
}

impl GracefulServer {
    pub fn shutdown_handle(&self) -> ShutdownHandle { self.control.clone() }

    pub fn serve(self, handler: impl Fn(Request) -> Response + Sync) -> io::Result<ShutdownResult> {
        self.run(true, |request, _| handler(request))
    }

    pub fn serve_streaming(self, handler: impl Fn(Request, &mut RequestBody<'_>) -> Response + Sync)
        -> io::Result<ShutdownResult> {
        self.run(false, handler)
    }

    fn run(self, buffer: bool, handler: impl Fn(Request, &mut RequestBody<'_>) -> Response + Sync)
        -> io::Result<ShutdownResult> {
        // A partially launched pool must never own sockets or invoke an
        // application. Construct a counted Worker only after publication.
        let result = super::phase::start_workers(
            self.server.protocol.options.workers + 1,
            || Ok(std::thread::Builder::new()),
            |index| {
                let worker = Worker { control: &self.control, index };
                worker.run(&self.server, buffer, &handler);
            },
            || self.monitor(),
        );
        if result.is_err() {
            // All children have exited. Preserve the original launch error.
            // Drop clears the unused slots and wakes retained control handles.
            let _ = self.control.stop();
        }
        result
    }

    fn monitor(&self) -> ShutdownResult {
        let shared = &self.control.shared;
        let state = shared.state.lock().unwrap();
        let mut state = shared.changed.wait_while(state, |s| s.stopped.is_none() && s.workers != 0).unwrap();
        while state.slots.iter().any(|slot| slot.is_some()) {
            let left = Duration::from_nanos(state.stopped.as_ref().unwrap().remaining());
            if left.is_zero() {
                state.expired = true;
                state.interrupt();
                shared.changed.notify_all();
                // The surrounding thread scope still joins every owner.
                return ShutdownResult::TimedOut;
            }
            state = shared.changed.wait_timeout(state, left).unwrap().0;
        }
        if state.expired { ShutdownResult::TimedOut } else { ShutdownResult::Drained }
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
