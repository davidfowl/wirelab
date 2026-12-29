//! Forward a server's requests to the one origin of a pool. spec/PROXY.md has the rules and the reasons.
#[cfg(feature = "contracts")]
use std::os::linux;
#[cfg(not(feature = "contracts"))]
use crate::shutdown::linux;
use crate::{message, room, shutdown, Output, ClientFault, ClientPool, ClientPoolError, ClientRequest, ClientTransport, ClientUpload, Fields, PendingReply, Request, RequestBody, Response, ResponseBody};
use std::fs::File;
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::os::fd::AsRawFd;
use std::sync::{Arc, Mutex};
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::Duration;

// RFC 9110 §7.6.1, whether Connection names them or not.
const HOP: &[&str] = &[
    "connection", "proxy-connection", "keep-alive", "te", "trailer", "transfer-encoding",
    "upgrade", "http2-settings", "proxy-authenticate", "proxy-authorization",
];
const WRITTEN: &[&str] = &["host", "content-length", "expect", "date", "forwarded", "x-real-ip"];
const ALLOW: &[u8] = b"GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS";
const BELL: u32 = 0o2_004_000; // Close on exec, and never block.

pub struct ProxyOptions {
    /// What stands for this proxy in Via. A request that already carries it has come
    /// around and is refused, so give each deployment its own. It says nothing about a host.
    pub name: String,
    /// More fields that only this proxy may write, such as a user name that it has verified.
    /// They are always removed from a client's request, also when nothing replaces them.
    pub own: Vec<String>,
    /// The most further proxies that an OPTIONS request with Max-Forwards may pass.
    pub max_forwards: usize,
    /// Forward a target with a segment that is one or two dots. An origin may resolve
    /// it to another path than the one a handler checked.
    pub allow_dot_segments: bool,
    /// Called with each failure. The client only learns a status.
    pub failed: Option<Box<dyn Fn(&ClientPoolError) + Send + Sync>>,
}

impl ProxyOptions {
    pub fn new(name: &str) -> Self {
        Self { name: name.to_owned(), own: Vec::new(), max_forwards: 10, allow_dot_segments: false, failed: None }
    }
}

pub struct Proxy<T: ClientTransport = TcpStream> {
    pool: Arc<ClientPool<T>>,
    options: ProxyOptions,
    own: Vec<String>,
}

// What goes to the origin.
struct Outgoing { headers: Fields, expect: bool }

impl<T: ClientTransport + Send + 'static> Proxy<T> {
    /// The caller still owns the pool and closes it. A name that is no token, or a field
    /// in `own` that a proxy cannot give away, is `InvalidInput`.
    pub fn new(pool: Arc<ClientPool<T>>, options: ProxyOptions) -> io::Result<Self> {
        let own: Vec<String> = options.own.iter().map(|name| fold(name)).collect();
        let kept = ["host", "content-length", "expect", "date", "via", "max-forwards"];
        if !token(options.name.as_bytes())
            || own.iter().any(|name| !token(name.as_bytes()) || HOP.contains(&name.as_str()) || kept.contains(&name.as_str())) {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        Ok(Self { pool, options, own })
    }

    /// Send a request to the origin and return its reply, from a streaming handler. Return
    /// the result at once, since its content still comes from the origin. A failure becomes
    /// a status. Add `fields`, such as X-Forwarded-For or one of `ProxyOptions::own`. The
    /// caller vouches for them. Any other field gives a 500, because a client could send it.
    pub fn forward(&self, request: &Request, body: &mut RequestBody<'_>, fields: Fields) -> Response {
        let outgoing = match self.prepare(request, body, fields) { Ok(it) => it, Err(refusal) => return refusal };
        let mut sent = ClientRequest::new(&request.method, &request.target);
        sent.headers = outgoing.headers;
        let client = match body.informs() {
            Ok(it) => it.map(Mutex::new),
            Err(error) => return self.failure(ClientPoolError::Unopened(error)),
        };
        let asker = body.descriptor();
        let cut = AtomicBool::new(false);
        let asked = outgoing.expect;
        let pass = |status: usize, fields: Fields| {
            // RFC 9110 §15.2. If we asked for a 100, the upload passes it on.
            if asked && status == 100 { return Ok(()); }
            let head = interim(status, fields)?;
            let Some(client) = &client else { return Ok(()); };
            let mut client = client.lock().unwrap();
            let (peer, write) = &mut *client;
            let mut output = Output::new(peer, *write);
            let result = output.write_all(&head).and_then(|_| output.flush());
            // It may be cut short, so nothing can follow it.
            if result.is_err() { cut.store(true, Ordering::Release); }
            result
        };
        sent.interim = Some(&pass);
        // Framing comes from the body that the server reads, never from a field.
        let result = if body.content_length() == Some(0) {
            self.pool.open_with(&sent, None, &|| {}, asker, false)
        } else {
            sent.expect_continue = outgoing.expect;
            let bell = match room::own(linux::eventfd2(0, BELL)) {
                Ok(bell) => File::from(bell),
                Err(error) => return self.failure(ClientPoolError::Unopened(error)),
            };
            let length = body.content_length();
            let mut source = Source { body: &mut *body, bell: bell.as_raw_fd(), turn: client.as_ref() };
            self.pool.open_with(&sent, Some(ClientUpload { source: &mut source, length, trailers: None }),
                &|| { let _ = (&bell).write(&1u64.to_le_bytes()); }, asker, true)
        };
        if cut.load(Ordering::Acquire) { body.cut(); }
        match result {
            Ok(reply) => answer(reply, request.method == "HEAD").unwrap_or_else(||
                self.failure(ClientPoolError::Failed { fault: ClientFault::BadReply, error: io::ErrorKind::InvalidData.into() })),
            // Nobody is left to tell, and the origin did nothing wrong.
            Err(ClientPoolError::Failed { fault: ClientFault::Local, .. }) if shutdown::left(asker) => {
                body.cut();
                Response::new(502, Vec::new())
            }
            Err(error) => self.failure(error),
        }
    }

    fn failure(&self, error: ClientPoolError) -> Response {
        if let Some(failed) = &self.options.failed { failed(&error); }
        let status = match &error {
            ClientPoolError::Refused => 400,
            ClientPoolError::Full | ClientPoolError::Closed => 503,
            ClientPoolError::Failed { fault: ClientFault::TimedOut, .. } => 504,
            ClientPoolError::Unopened(error) if error.kind() == io::ErrorKind::TimedOut => 504,
            _ => 502,
        };
        Response::new(status, Vec::new())
    }

    fn prepare(&self, request: &Request, body: &RequestBody<'_>, fields: Fields) -> Result<Outgoing, Response> {
        let refuse = |status| Err(Response::new(status, Vec::new()));
        if matches!(request.method.as_str(), "CONNECT" | "TRACE") { return Err(allow(405)); }
        if !self.options.allow_dot_segments && dot_segment(&request.target) { return refuse(400); }
        let Some(named) = named(&request.headers) else { return refuse(400); };
        let mut headers = Fields::new();
        let mut via: Option<Vec<u8>> = None;
        let mut hops = None;
        let mut expect = false;
        for (name, value) in &request.headers {
            let known = fold(name);
            // A loop has to be seen even if the last sender named Via in Connection.
            if known == "via" {
                if mentions(value, &self.options.name) { return refuse(508); }
                if !named.contains(&known) {
                    via = Some(match via { None => value.clone(), Some(before) => [&before[..], b", ", value].concat() });
                }
                continue;
            }
            if known == "expect" { expect = true; }
            if HOP.contains(&known.as_str()) || WRITTEN.contains(&known.as_str()) || self.own.contains(&known)
                || known.starts_with("x-forwarded-") || named.contains(&known) { continue; }
            if known == "max-forwards" && request.method == "OPTIONS" {
                let Some(left) = count(value).filter(|_| hops.is_none()) else { return refuse(400); };
                hops = Some(left);
                continue;
            }
            headers.push((name.clone(), value.clone()));
        }
        // RFC 9110 §7.6.2. At zero we are the last recipient. lean/Proxy.lean has the rule.
        if hops == Some(0) { return Err(allow(200)); }
        if let Some(more) = hops {
            headers.push(("Max-Forwards".to_owned(), (more - 1).min(self.options.max_forwards).to_string().into_bytes()));
        }
        // Ours go in last, after the removals, so that no client can take one out.
        let ours = format!("1.1 {}", self.options.name).into_bytes();
        headers.push(("Via".to_owned(), match via { None => ours, Some(before) => [&before[..], b", ", &ours].concat() }));
        for (name, value) in fields {
            let known = fold(&name);
            if !self.own.contains(&known) && !known.starts_with("x-forwarded-") && known != "forwarded" && known != "x-real-ip" {
                return refuse(500);
            }
            headers.push((name, value));
        }
        Ok(Outgoing { headers, expect: expect && body.content_length() != Some(0) })
    }
}

fn answer<T: ClientTransport + Send + 'static>(mut reply: PendingReply<T>, head: bool) -> Option<Response> {
    let status = reply.status;
    if status == 426 { return None; }
    let headers = std::mem::take(&mut reply.headers);
    // A reply to HEAD has no content but may state how long it would be.
    let length = if head { stated(&headers) } else { reply.content_length() };
    let mut response = if let Some(unsent) = reply.unsent.take() {
        // The request goes on. If either side fails, both end and the reply does not look whole.
        Response::duplex(status, move |both| {
            both.parallel(|source| unsent.finish(source, T::abort_upload),
                          |write| reply.copy(&mut Segments(write)).map(|_| ()).map_err(|_| io::ErrorKind::BrokenPipe.into()))?;
            reply.sent();
            Ok(())
        })
    } else if reply.has_content() || head && !matches!(status, 204 | 205 | 304) {
        Response::stream(status, length, move |body| {
            match reply.copy_to(&mut Sink(body)) { Ok(_) => Ok(()), Err(_) => Err(io::ErrorKind::BrokenPipe.into()) }
        })
    } else { Response::new(status, Vec::new()) };
    response.headers = passed(headers)?;
    Some(response)
}

fn interim(status: usize, fields: Fields) -> io::Result<Vec<u8>> {
    let Some(fields) = passed(fields) else { return Err(io::ErrorKind::InvalidData.into()); };
    let mut head = format!("HTTP/1.1 {status} {}\r\n", if status == 103 { "Early Hints" } else { "" }).into_bytes();
    for (name, value) in fields {
        head.extend_from_slice(name.as_bytes());
        head.extend_from_slice(b": ");
        head.extend_from_slice(&value);
        head.extend_from_slice(b"\r\n");
    }
    head.extend_from_slice(b"\r\n");
    Ok(head)
}

// What of a reply goes to the client, or None if it cannot be written.
fn passed(headers: Fields) -> Option<Fields> {
    let named = named(&headers)?;
    let mut kept = Fields::new();
    let mut size = 0;
    for (name, value) in headers {
        let known = fold(&name);
        if HOP.contains(&known.as_str()) || matches!(known.as_str(), "content-length" | "date") || named.contains(&known) { continue; }
        // The server refuses these after we have returned. Refuse them here, as a bad reply.
        if !token(name.as_bytes()) || matches!(known.as_str(), "host" | "expect")
            || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c)) { return None; }
        size += name.len() + value.len() + 4;
        kept.push((name, value));
    }
    // Room for the fields that the server adds: Date, Connection and the framing.
    if kept.len() > message::MAX_FIELDS - 4 || size > message::SECTION - 1024 { None } else { Some(kept) }
}

fn allow(status: usize) -> Response {
    let mut response = Response::new(status, Vec::new());
    response.headers.push(("Allow".to_owned(), ALLOW.to_vec()));
    response
}

// Some applications read X_Real_IP and X-Real-IP as one name.
fn fold(name: &str) -> String { name.replace('_', "-").to_ascii_lowercase() }

fn token(text: &[u8]) -> bool { !text.is_empty() && text.iter().all(|&c| message::token(c)) }

// None for a Connection field that is not a list of tokens.
fn named(fields: &Fields) -> Option<Vec<String>> {
    let mut names = Vec::new();
    for (name, value) in fields {
        if !name.eq_ignore_ascii_case("connection") { continue; }
        for part in value.split(|&c| c == b',') {
            let option = message::trim(part);
            if option.is_empty() { continue; }
            if !token(option) { return None; }
            names.push(fold(std::str::from_utf8(option).ok()?));
        }
    }
    Some(names)
}

fn dot_segment(target: &str) -> bool {
    let path = target.split_once('?').map_or(target, |(path, _)| path);
    path.split('/').any(|part| part.len() <= 6 && matches!(part.to_ascii_lowercase().replace("%2e", ".").as_str(), "." | ".."))
}

fn mentions(value: &[u8], name: &str) -> bool {
    value.split(|c| b" \t,()".contains(c)).any(|part| part.eq_ignore_ascii_case(name.as_bytes()))
}

fn count(value: &[u8]) -> Option<usize> {
    if value.is_empty() || !value.iter().all(u8::is_ascii_digit) { return None; }
    Some(message::number(value, 10).unwrap_or(usize::MAX))
}

fn stated(fields: &Fields) -> Option<usize> {
    fields.iter().find(|(name, _)| name.eq_ignore_ascii_case("content-length")).and_then(|(_, value)| message::number(value, 10))
}

// The request's content as the client's upload. The bell ends a wait for a slow sender,
// so that the reply can pass. Only a read inside a chunk's size cannot be ended that way,
// and the body's time limit ends it.
struct Source<'a, 'b> {
    body: &'a mut RequestBody<'b>,
    bell: i32,
    // Whoever writes to the client holds this: a 100 here, or an interim reply.
    turn: Option<&'a Mutex<(TcpStream, Duration)>>,
}

impl Read for Source<'_, '_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        if !self.body.is_complete() {
            let _turn = self.turn.map(|turn| turn.lock().unwrap());
            self.body.granted()?;
        }
        if !self.body.ready(self.bell)? { return Err(io::ErrorKind::Interrupted.into()); }
        self.body.read(dst)
    }
}

struct Segments<'a>(&'a mut dyn FnMut(&[u8]) -> io::Result<()>);

impl Write for Segments<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        (self.0)(bytes)?;
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

struct Sink<'a, 'b>(&'a mut ResponseBody<'b>);

impl Write for Sink<'_, '_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.0.write(bytes)?;
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}
