//! One client for many hosts, over the caller's transport. See spec/CLIENT-HOSTS.md.
use crate::client_pool::Pooled;
use crate::{target, ClientDownload, ClientPool, ClientPoolError, ClientPoolOptions, ClientRequest, ClientTransport, ClientUpload, PendingReply, Response};
use std::io::{self, Write};
use std::net::TcpStream;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

/// Opens connections to one host.
pub type Connector<T> = Box<dyn Fn() -> io::Result<T> + Send + Sync>;

/// Keeps a `ClientPool` for each host and port that is in use, and limits the connections of
/// all of them together. Dropping it closes it, and running requests end by themselves.
pub struct ClientHosts<T: ClientTransport = TcpStream> {
    hub: Arc<Hub<T>>,
    options: ClientPoolOptions,
    // The port of an authority that names none.
    usual: u16,
    connector: Box<dyn Fn(&str, u16) -> io::Result<Connector<T>> + Send + Sync>,
}

struct Entry<T> {
    name: String,
    id: u64,
    pool: Arc<ClientPool<T>>,
    // Requests on their way into the pool. Later the pool counts their places.
    users: usize,
}

struct Known<T> { entries: Vec<Entry<T>>, ids: u64, closed: bool }

// A request that waits here already has a place in its own pool.
struct Turn<T> {
    ticket: u64,
    pool: u64,
    bell: Arc<Condvar>,
    // A connection, or the right to open one.
    grant: Option<Option<Pooled<T>>>,
}

struct Places<T> { taken: usize, waiting: Vec<Turn<T>>, tickets: u64, closed: bool }

/// What the pools share. First come, first served.
pub(crate) struct Hub<T> {
    most: usize,
    known: Mutex<Known<T>>,
    places: Mutex<Places<T>>,
    drained: Condvar,
}

impl<T: ClientTransport> Hub<T> {
    pub(crate) fn wanted(&self) -> bool { self.places.lock().unwrap().waiting.iter().any(|turn| turn.grant.is_none()) }

    pub(crate) fn take(&self, pool: u64, wait: Duration) -> Result<Option<Pooled<T>>, ClientPoolError> {
        let start = Instant::now();
        let mut places = self.places.lock().unwrap();
        if places.closed { return Err(ClientPoolError::Closed); }
        if places.taken < self.most {
            places.taken += 1;
            return Ok(None);
        }
        places.tickets += 1;
        let ticket = places.tickets;
        let bell = Arc::new(Condvar::new());
        places.waiting.push(Turn { ticket, pool, bell: bell.clone(), grant: None });
        drop(places);
        self.evict();
        places = self.places.lock().unwrap();
        loop {
            let at = places.waiting.iter().position(|turn| turn.ticket == ticket).unwrap();
            // Look before giving up. The wait can end by both at once.
            let left = wait.saturating_sub(start.elapsed());
            if places.waiting[at].grant.is_some() || places.closed || left.is_zero() {
                let turn = places.waiting.remove(at);
                return match turn.grant {
                    Some(grant) => Ok(grant),
                    None if places.closed => Err(ClientPoolError::Closed),
                    None => Err(ClientPoolError::Full),
                };
            }
            places = bell.wait_timeout(places, left).unwrap().0;
        }
    }

    /// After the connection has closed.
    pub(crate) fn give(&self) {
        let mut places = self.places.lock().unwrap();
        if let Some(turn) = places.waiting.iter_mut().find(|turn| turn.grant.is_none()) {
            turn.grant = Some(None);
            turn.bell.notify_all();
            return;
        }
        places.taken -= 1;
        if places.taken == 0 { self.drained.notify_all(); }
    }

    /// Hand over a connection and its place, if it is the turn of a request to the same host.
    pub(crate) fn offer(&self, pool: u64, held: Pooled<T>) -> Option<Pooled<T>> {
        let mut places = self.places.lock().unwrap();
        if let Some(turn) = places.waiting.iter_mut().find(|turn| turn.grant.is_none()) && turn.pool == pool {
            turn.grant = Some(Some(held));
            turn.bell.notify_all();
            return None;
        }
        Some(held)
    }

    /// Close the connection that has been idle longest, whoever's it is.
    pub(crate) fn evict(&self) {
        let known = self.known.lock().unwrap();
        let mut oldest: Option<(Instant, Arc<ClientPool<T>>)> = None;
        for entry in &known.entries {
            if let Some(since) = entry.pool.oldest() && oldest.as_ref().is_none_or(|(least, _)| since < *least) {
                oldest = Some((since, entry.pool.clone()));
            }
        }
        drop(known);
        if let Some((_, pool)) = oldest { pool.evict(); }
    }

    /// A pool without a connection or a request is nobody's. It keeps no memory for a host
    /// that was asked once.
    pub(crate) fn emptied(&self, id: u64) {
        let mut known = self.known.lock().unwrap();
        let gone = known.entries.iter().position(|entry| entry.id == id && entry.users == 0 && entry.pool.empty());
        let gone = gone.map(|at| known.entries.remove(at));
        drop(known);
        drop(gone);
    }

    // The pools have no timer, so every request closes what is too old, for all hosts.
    fn sweep(&self) {
        let pools: Vec<(u64, Arc<ClientPool<T>>)> = self.known.lock().unwrap().entries.iter().map(|entry| (entry.id, entry.pool.clone())).collect();
        for (id, pool) in pools {
            pool.sweep();
            self.emptied(id);
        }
    }

    fn close(&self) {
        let mut known = self.known.lock().unwrap();
        known.closed = true;
        // The pools and this refer to each other. Running requests keep theirs until they end.
        let entries = std::mem::take(&mut known.entries);
        drop(known);
        let mut places = self.places.lock().unwrap();
        places.closed = true;
        for turn in &places.waiting { turn.bell.notify_all(); }
        drop(places);
        for entry in &entries { entry.pool.close(); }
    }
}

// Its request is on the way into the pool.
struct Visit<'a, T: ClientTransport> { hub: &'a Hub<T>, id: u64, pool: Arc<ClientPool<T>> }

impl<T: ClientTransport> Drop for Visit<'_, T> {
    fn drop(&mut self) {
        if let Some(entry) = self.hub.known.lock().unwrap().entries.iter_mut().find(|entry| entry.id == self.id) { entry.users -= 1; }
        self.hub.emptied(self.id);
    }
}

impl<T: ClientTransport + 'static> ClientHosts<T> {
    /// At most `most` connections to all hosts, which may not be less than what `options`
    /// allows for one. Its wait covers both limits. `connector` is asked once for each pool.
    /// It gets the host in lower case, without the brackets of an IPv6 address, and the port:
    ///
    /// `|host, port| { let to = ClientConnect::new(host, port, choices())?; Ok(Box::new(move || to.open())) }`
    ///
    /// A server that takes host names from outside wants `public_address` in those choices.
    pub fn new(most: usize, options: ClientPoolOptions,
               connector: impl Fn(&str, u16) -> io::Result<Connector<T>> + Send + Sync + 'static) -> io::Result<Self> {
        if options.max_connections == 0 || most < options.max_connections { return Err(io::ErrorKind::InvalidInput.into()); }
        let hub = Hub {
            most,
            known: Mutex::new(Known { entries: Vec::new(), ids: 0, closed: false }),
            places: Mutex::new(Places { taken: 0, waiting: Vec::new(), tickets: 0, closed: false }),
            drained: Condvar::new(),
        };
        Ok(Self { hub: Arc::new(hub), options, usual: 80, connector: Box::new(connector) })
    }

    /// The port of an authority that names none. It is 80, and HTTPS wants 443 here. It is set
    /// before the first request.
    pub fn default_port(mut self, port: u16) -> Self {
        self.usual = port;
        self
    }

    /// Send a request to a host[:port], as `ClientPool::send` does. One that is not valid is `Refused`.
    pub fn send(&self, authority: &str, request: &ClientRequest<'_>) -> Result<Response, ClientPoolError> {
        self.visit(authority)?.pool.send(request)
    }

    pub fn download(&self, authority: &str, request: &ClientRequest<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.visit(authority)?.pool.download(request, sink)
    }

    pub fn upload(&self, authority: &str, request: &ClientRequest<'_>, upload: ClientUpload<'_>, sink: &mut dyn Write) -> Result<ClientDownload, ClientPoolError> {
        self.visit(authority)?.pool.upload(request, upload, sink)
    }

    pub fn open(&self, authority: &str, request: &ClientRequest<'_>, upload: Option<ClientUpload<'_>>) -> Result<PendingReply<T>, ClientPoolError> {
        self.visit(authority)?.pool.open(request, upload)
    }

    /// Hosts with a connection or a request right now. This closes connections that are too old.
    pub fn count(&self) -> usize {
        self.hub.sweep();
        self.hub.known.lock().unwrap().entries.len()
    }

    /// Refuse new and waiting requests and close every idle connection. Requests that
    /// have a connection run to their end. This does not wait for them.
    pub fn close(&self) { self.hub.close(); }

    /// Wait until it is closed and no connection is left.
    pub fn wait_closed(&self) {
        let places = self.hub.places.lock().unwrap();
        let _places = self.hub.drained.wait_while(places, |it| !it.closed || it.taken != 0).unwrap();
    }

    fn visit(&self, authority: &str) -> Result<Visit<'_, T>, ClientPoolError> {
        let (host, port) = split(authority, self.usual).ok_or(ClientPoolError::Refused)?;
        let name = spell(&host, port, self.usual);
        self.hub.sweep();
        let mut known = self.hub.known.lock().unwrap();
        if known.closed { return Err(ClientPoolError::Closed); }
        if let Some(entry) = known.entries.iter_mut().find(|entry| entry.name == name) {
            entry.users += 1;
            return Ok(Visit { hub: &self.hub, id: entry.id, pool: entry.pool.clone() });
        }
        known.ids += 1;
        let id = known.ids;
        let connect = (self.connector)(host.trim_start_matches('[').trim_end_matches(']'), port).map_err(ClientPoolError::Unopened)?;
        let pool = ClientPool::within(&name, self.options, connect, Some((self.hub.clone(), id))).map_err(|_| ClientPoolError::Refused)?;
        let pool = Arc::new(pool);
        known.entries.push(Entry { name, id, pool: pool.clone(), users: 1 });
        Ok(Visit { hub: &self.hub, id, pool })
    }
}

impl<T: ClientTransport> Drop for ClientHosts<T> {
    fn drop(&mut self) { self.hub.close(); }
}

// Two spellings are one host only if they differ in case or in saying the usual port.
pub(crate) fn spell(host: &str, port: u16, usual: u16) -> String { if port == usual { host.to_owned() } else { format!("{host}:{port}") } }

pub(crate) fn split(authority: &str, usual: u16) -> Option<(String, u16)> {
    target::authority(authority, false)?;
    let host = authority.to_ascii_lowercase();
    if host.ends_with(']') { return Some((host, usual)); }
    let Some((name, port)) = host.rsplit_once(':') else { return Some((host, usual)); };
    let port = port.parse::<u16>().ok()?;
    if port == 0 { None } else { Some((name.to_owned(), port)) }
}
