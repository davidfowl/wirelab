//! One ordinary HTTP/1.1 exchange at a time on an owned transport.
use crate::{message, phase, target, Fields, Response};
use std::io::{self, BufReader, Write};
use std::net::TcpStream;
use std::time::Duration;

pub struct ClientOptions {
    pub read_timeout: Duration,
    pub write_timeout: Duration,
    pub max_interim: usize,
}

impl Default for ClientOptions {
    fn default() -> Self {
        Self {
            read_timeout: Duration::from_secs(phase::BODY_SECONDS),
            write_timeout: Duration::from_secs(phase::BODY_SECONDS),
            max_interim: 16,
        }
    }
}

pub struct ClientRequest<'a> {
    pub method: &'a str,
    pub target: &'a str,
    pub headers: Fields,
    pub body: &'a [u8],
}

impl<'a> ClientRequest<'a> {
    pub fn new(method: &'a str, target: &'a str) -> Self {
        Self { method, target, headers: Vec::new(), body: &[] }
    }

    fn encode(&self, authority: &str) -> Option<Vec<u8>> {
        let method = self.method;
        let path = self.target;
        if method.is_empty() || !method.bytes().all(message::token) || method == "CONNECT"
            || !(path.starts_with('/') || path == "*")
            || method.len() > message::LINE_WIRE || path.len() > message::LINE_WIRE
            || self.body.len() > message::MAX_BODY
            || (!self.body.is_empty() && matches!(method, "HEAD" | "GET" | "TRACE" | "DELETE" | "OPTIONS"))
        { return None; }
        target::resolve(method, path, authority)?;
        let sized = !self.body.is_empty() || matches!(method, "POST" | "PUT" | "PATCH");
        if self.headers.len() > message::MAX_FIELDS - 1 - sized as usize { return None; }
        // RFC 9112 §§3.2, 6.3. The connection generates Host and framing.
        let mut head = format!("{method} {path} HTTP/1.1\r\n").into_bytes();
        if head.len() > message::LINE_WIRE { return None; }
        Response::append_field(&mut head, "Host", authority.as_bytes(), 0)?;
        for (name, value) in &self.headers {
            if ["host", "content-length", "transfer-encoding", "connection", "te", "trailer",
                "expect", "upgrade", "keep-alive", "proxy-connection"].iter()
                .any(|owned| name.eq_ignore_ascii_case(owned)) { return None; }
            Response::append_field(&mut head, name, value, 0)?;
        }
        if sized {
            Response::append_field(&mut head, "Content-Length", self.body.len().to_string().as_bytes(), 0)?;
        }
        head.extend_from_slice(b"\r\n");
        if head.len() > message::SECTION { return None; }
        Some(head)
    }
}

pub struct ClientConnection {
    reader: Option<BufReader<TcpStream>>,
    authority: String,
    options: ClientOptions,
}

impl ClientConnection {
    pub fn new(socket: TcpStream, authority: &str, options: ClientOptions) -> io::Result<Self> {
        if authority.len() > message::LINE_WIRE - 8 || target::resolve("GET", "/", authority).is_none()
            || options.read_timeout.is_zero() || options.read_timeout.as_nanos() > u64::MAX as u128
            || options.write_timeout.is_zero()
        { return Err(io::ErrorKind::InvalidInput.into()); }
        socket.set_write_timeout(Some(options.write_timeout))?;
        socket.set_nodelay(true)?;
        Ok(Self { reader: Some(BufReader::new(socket)), authority: authority.to_owned(), options })
    }

    pub fn can_send(&self) -> bool { self.reader.is_some() }

    pub fn send(&mut self, request: &ClientRequest<'_>) -> io::Result<Response> {
        let head = request.encode(&self.authority).ok_or(io::ErrorKind::InvalidInput)?;
        // Take before writing. Every failure drops the socket, including a
        // partial write, an incomplete trailer or unexpected 101 (RFC 9112 §8).
        let mut reader = self.reader.take().ok_or(io::ErrorKind::NotConnected)?;
        reader.get_mut().write_all(&head)?;
        reader.get_mut().write_all(request.body)?;
        let mut phase = phase::Phase::new(&mut reader, self.options.read_timeout);
        let result = receive(&mut phase, request.method, self.options.max_interim);
        let Some((response, close)) = result else {
            return Err(if phase.timed_out { io::ErrorKind::TimedOut } else { io::ErrorKind::InvalidData }.into());
        };
        // RFC 9112 §9.2. With no outstanding successor, read-ahead has
        // no owner. Never assign it to a request that has yet to be sent.
        if !close && reader.buffer().is_empty() { self.reader = Some(reader); }
        Ok(response)
    }
}

fn receive(reader: &mut phase::Phase<'_>, method: &str, mut remaining: usize) -> Option<(Response, bool)> {
    let mut line = Vec::new();
    loop {
        if !message::line(reader, &mut line, message::LINE_WIRE)? { return None; }
        let h = message::read_head(reader, &line, Some(method))?;
        if h.status == 101 { return None; }
        // RFC 9112 §9.2. A 103 leaves the original method outstanding.
        if h.status < 200 {
            remaining = remaining.checked_sub(1)?;
            continue;
        }
        let (body, trailers) = message::read_sections(reader, &h)?;
        return Some((Response { status: h.status, headers: h.fields, body, trailers }, h.close));
    }
}
