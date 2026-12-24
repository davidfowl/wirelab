//! Buffered HTTP/1.1 request/response API. The caller owns routing.
mod capability;
mod codings;
mod date;
mod expectations;
mod extension_table;
mod extensions;
mod guard;
mod invitation_table;
mod literal_table;
mod message;
mod phase;
use phase::Phase;
mod policy;
mod target;
mod upgrade_table;
mod version_table;
#[cfg(feature = "contracts")]
use chain as coding_table;
#[cfg(not(feature = "contracts"))]
mod coding_table;
#[cfg(feature = "contracts")]
use lines as line_table;
#[cfg(not(feature = "contracts"))]
mod line_table;

use std::io::{self, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

#[cfg(not(feature = "contracts"))]
mod outbound {
    pub fn field_fits(name: usize, value: usize) -> u8 {
        let pair = super::message::LINE_WIRE - 4;
        (name != 0 && name <= pair && value <= pair - name) as u8
    }

    pub fn capacity(close: bool, length: bool) -> usize {
        super::message::MAX_FIELDS - 1 - close as usize - length as usize
    }

    pub fn plan(status: usize, size: usize, head: bool) -> u8 {
        match status {
            204 | 304 if size == 0 => 1,
            205 if size == 0 => 2,
            204 | 205 | 304 => 0,
            200..=599 if head => 2,
            200..=599 => 3,
            _ => 0,
        }
    }
}

pub type Fields = Vec<(String, Vec<u8>)>;

pub struct Request {
    pub method: String,
    pub target: String,
    pub authority: String,
    pub headers: Fields,
    pub body: Vec<u8>,
    pub trailers: Fields,
}

impl Request {
    pub fn path(&self) -> &str {
        self.target.split('?').next().unwrap_or("")
    }
}

pub struct Response {
    pub status: usize,
    pub headers: Fields,
    pub body: Vec<u8>,
}

impl Response {
    pub fn new(status: usize, body: Vec<u8>) -> Self {
        Self { status, headers: Vec::new(), body }
    }

    pub fn text(status: usize, text: &str) -> Self {
        let mut response = Self::new(status, text.as_bytes().to_vec());
        response.headers.push(("Content-Type".to_string(), b"text/plain; charset=utf-8".to_vec()));
        response
    }

    fn head(&self, close: bool, head_only: bool) -> Option<(Vec<u8>, bool)> {
        // RFC 9110 §8.6 and RFC 9112 §6.3. HEAD carries metadata only.
        // A 205 needs an explicit zero to delimit a persistent response.
        let plan = outbound::plan(self.status, self.body.len(), head_only);
        if plan == 0 { return None; }
        let length = plan >= 2;
        // Include generated fields before accepting the application fields.
        if self.headers.len() > outbound::capacity(close, length) { return None; }
        let status = if self.status == 200 { "200 OK".to_string() } else { format!("{} ", self.status) };
        let mut bytes = date::start(&status)?.into_bytes();
        for (name, value) in &self.headers {
            // RFC 9112 §5. Validate the complete "name: value" width before copying.
            // Host and Expect are reserved by the buffered API (spec/SECTIONS.md).
            if outbound::field_fits(name.len(), value.len()) == 0
                || !name.bytes().all(message::token)
                || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c))
                || matches!(name.to_ascii_lowercase().as_str(), "content-length" | "transfer-encoding" |
                    "connection" | "date" | "te" | "keep-alive" | "trailer" | "proxy-connection" | "upgrade" | "host" | "expect") {
                return None;
            }
            bytes.extend_from_slice(name.as_bytes());
            bytes.extend_from_slice(b": ");
            bytes.extend_from_slice(value);
            bytes.extend_from_slice(b"\r\n");
            if bytes.len() > message::SECTION { return None; }
        }
        if close { bytes.extend_from_slice(b"Connection: close\r\n"); }
        if length { write!(bytes, "Content-Length: {}\r\n", self.body.len()).ok()?; }
        bytes.extend_from_slice(b"\r\n");
        if bytes.len() > message::SECTION { return None; }
        Some((bytes, plan == 3))
    }
}

const MAX_REQUESTS: usize = 100;

pub struct ServerOptions {
    pub max_requests: usize,
    pub max_body_bytes: usize,
    /// Absolute budget for the start line and all header fields.
    pub header_timeout: Duration,
    /// Includes chunk framing and trailers. Starts after any 100 Continue.
    pub body_timeout: Duration,
    /// Per blocking socket write.
    pub write_timeout: Duration,
}

impl Default for ServerOptions {
    fn default() -> Self {
        Self {
            max_requests: MAX_REQUESTS,
            max_body_bytes: message::MAX_BODY,
            header_timeout: Duration::from_secs(phase::HEADER_SECONDS),
            body_timeout: Duration::from_secs(phase::BODY_SECONDS),
            write_timeout: Duration::from_secs(30),
        }
    }
}

pub struct Server {
    listener: TcpListener,
    options: ServerOptions,
}

impl Server {
    pub fn bind(address: &str, options: ServerOptions) -> io::Result<Self> {
        if !(1..=MAX_REQUESTS).contains(&options.max_requests) || options.max_body_bytes > message::MAX_BODY
            || [options.header_timeout, options.body_timeout, options.write_timeout]
                .iter().any(|timeout| timeout.is_zero() || timeout.as_nanos() > u64::MAX as u128) {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "invalid server options"));
        }
        Ok(Self { listener: TcpListener::bind(address)?, options })
    }

    /// Retain application state across connections. The handler runs serially.
    pub fn serve(&self, mut handler: impl FnMut(Request) -> Response) -> io::Result<()> {
        loop {
            let (socket, _) = self.listener.accept()?;
            self.serve_connection(socket, &mut handler);
        }
    }

    pub fn serve_connection(&self, socket: TcpStream, mut handler: impl FnMut(Request) -> Response) -> Option<()> {
        socket.set_write_timeout(Some(self.options.write_timeout)).ok()?;
        let mut reader = BufReader::new(socket);
        for index in 0..self.options.max_requests {
            let mut line = Vec::new();
            let mut head = Phase::new(&mut reader, self.options.header_timeout);
            match message::line(&mut head, &mut line, message::LINE_WIRE) {
                Some(false) => return Some(()),
                None if head.timed_out => return None,
                None => return date::reject(reader.get_mut(), "400 Bad Request"),
                Some(true) => {}
            }
            if message::unsupported_major(&line) {
                return date::reject(reader.get_mut(), "505 HTTP Version Not Supported");
            }
            let Some(h) = message::read_head(&mut head, &line, None) else {
                if head.timed_out { return None; }
                return date::reject(reader.get_mut(), "400 Bad Request");
            };
            let limit = self.options.max_body_bytes;
            if h.too_large || h.size > limit {
                return date::reject(reader.get_mut(), "413 Content Too Large");
            }
            match capability::request_error(h.mode, h.unsupported) {
                0 => {}
                501 => return date::reject(reader.get_mut(), "501 Not Implemented"),
                _ => return date::reject(reader.get_mut(), "400 Bad Request"),
            }
            if h.refused_expectation {
                return date::reject(reader.get_mut(), "417 Expectation Failed");
            }
            if h.method == "CONNECT" {
                return date::reject(reader.get_mut(), "501 Not Implemented");
            }
            if h.expect && (h.mode == policy::Mode::Chunks || h.size > 0) {
                reader.get_mut().write_all(b"HTTP/1.1 100 Continue\r\n\r\n").ok()?;
            }
            let mut body = Vec::new();
            // RFC 9112 §9.3 requires reading the whole request or closing. Even an
            // application that ignores the body must never inherit a partial read
            // as the next request (CVE-2022-22720, evidence/DRAIN.md).
            let mut payload = Phase::new(&mut reader, self.options.body_timeout);
            let Some(trailers) = message::pump_bounded(&mut payload, &h, &mut body, limit) else {
                if payload.timed_out { return None; }
                return date::reject(reader.get_mut(), "400 Bad Request");
            };
            let close = h.close || index + 1 == self.options.max_requests;
            let head_only = h.method == "HEAD";
            // RFC 9112 §9.3.2. Finish the handler before the next dispatch.
            // Ordering writes alone can hide a stale GET (spec/PIPELINING.md).
            let response = handler(Request {
                method: h.method, target: h.target, authority: h.authority,
                headers: h.fields, body, trailers,
            });
            let Some((head, send_body)) = response.head(close, head_only) else {
                return date::reject(reader.get_mut(), "500 Internal Server Error");
            };
            reader.get_mut().write_all(&head).ok()?;
            if send_body { reader.get_mut().write_all(&response.body).ok()?; }
            if close { break; }
        }
        Some(())
    }
}
