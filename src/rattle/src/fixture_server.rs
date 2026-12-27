//! TCP adapter for the conformance fixture. The public library runs its
//! own listener in room.rs and shares the head and body readers in message.rs.
use crate::{capability, date, fixture::{self, Plan}, handoff, message, phase::{self, Phase, MAX_REQUESTS}, policy};
use std::io::{BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::time::Duration;

struct Chunks(TcpStream);
impl Write for Chunks {
    fn write(&mut self, block: &[u8]) -> std::io::Result<usize> {
        if block.is_empty() { return Ok(0); }
        write!(self.0, "{:x}\r\n", block.len())?;
        self.0.write_all(block)?;
        self.0.write_all(b"\r\n")?;
        Ok(block.len())
    }
    fn flush(&mut self) -> std::io::Result<()> { self.0.flush() }
}

// Standalone test origin. The library binds the caller's address.
const ADDRESS: &str = "127.0.0.1:18092";
const WRITE_SECONDS: u64 = 10;

fn serve(socket: TcpStream) -> Option<()> {
    // Send small payloads without waiting for an ACK of the response head.
    socket.set_nodelay(true).ok()?;
    socket
        .set_write_timeout(Some(Duration::from_secs(WRITE_SECONDS)))
        .ok()?;
    let mut reader = BufReader::new(socket);
    let outcome = session(&mut reader);
    phase::finish_output(reader.get_mut(), Duration::from_millis(phase::DRAIN_MILLIS));
    outcome
}

fn session(mut stream: &mut BufReader<TcpStream>) -> Option<()> {
    let mut line = Vec::new();
    for index in 0..MAX_REQUESTS {
        let mut head = Phase::new(stream, Duration::from_secs(phase::HEADER_SECONDS));
        // RFC 9112 §2.2. Ignore one empty line before a request line. Some clients
        // send a CRLF after a body. Exactly one, so the skip is bounded
        // (CVE-2003-0132). See spec/FRAMING.md.
        for attempt in 0..2 {
            match message::line(&mut head, &mut line, message::LINE_WIRE) {
                Some(false) => return Some(()),
                Some(true) => {}
                None if head.timed_out => return None,
                None => {
                    return date::reject(stream.get_mut(), message::overlong_status(&line));
                }
            }
            if attempt == 1 || !line.is_empty() { break; }
        }
        if message::unsupported_major(&line) {
            let head = date::start("505 HTTP Version Not Supported")?;
            let body = if line.starts_with(b"HEAD ") { "" } else { "HTTP/1.1 required\n" };
            let response = format!("{head}Connection: close\r\nContent-Type: text/plain\r\nContent-Length: 18\r\n\r\n{body}");
            return stream.get_mut().write_all(response.as_bytes()).ok();
        }
        let mut refusal = "400 Bad Request";
        let Some(h) = message::read_head_reporting(&mut head, &line, None, Some(handoff::PROTOCOL), &mut refusal) else {
            if head.timed_out { return None; }
            return date::reject(stream.get_mut(), refusal);
        };
        let error = capability::request_error(h.mode, h.unsupported);
        if error == 400 {
            return date::reject(stream.get_mut(), "400 Bad Request");
        }
        if error == 501 {
            return date::reject(stream.get_mut(), "501 Not Implemented");
        }
        if h.refused_expectation {
            return date::reject(stream.get_mut(), "417 Expectation Failed");
        }
        if h.misdirected {
            return date::reject(stream.get_mut(), "421 Misdirected Request");
        }
        let Some(plan) = fixture::prepare(&h) else {
            return date::reject(stream.get_mut(), "400 Bad Request");
        };
        let last = index + 1 == MAX_REQUESTS;
        if matches!(plan, Plan::Handoff) {
            return handoff::serve(&mut stream, &h, last);
        }
        if h.expect && (h.mode == policy::Mode::Chunks || h.size > 0) {
            // RFC 9110 §10.1.1. A final rejection precedes the upload.
            // Unread bytes rule out reuse (RFC 9112 §9.3).
            if plan.early_final() {
                return reply(stream.get_mut(), plan, true, h.method == "HEAD", &[], &[]);
            }
            stream.get_mut().write_all(b"HTTP/1.1 100 Continue\r\n\r\n").ok()?;
        }
        let close = h.close || last;
        if matches!(plan, Plan::Stream) {
            stream_echo(stream, &h, close)?;
        } else {
            let mut body = Vec::new();
            let mut payload = Phase::new(stream, Duration::from_secs(phase::BODY_SECONDS));
            let mut over = false;
            let pumped = if plan.buffers_body() {
                message::pump_reporting(&mut payload, &h, &mut body, message::MAX_BODY, &mut over)
            } else {
                message::pump_reporting(&mut payload, &h, &mut std::io::sink(), message::MAX_BODY, &mut over)
            };
            let Some(trailers) = pumped else {
                if payload.timed_out { return None; }
                if over { return date::reject(stream.get_mut(), "431 Request Header Fields Too Large"); }
                return date::reject(stream.get_mut(), "400 Bad Request");
            };
            reply(stream.get_mut(), plan, close, h.method == "HEAD", &body, &trailers)?;
        }
        if close { return Some(()); }
    }
    Some(())
}

fn connection(close: bool) -> &'static str {
    if close { "Connection: close\r\n" } else { "" }
}

fn stream_echo(stream: &mut BufReader<TcpStream>, head: &message::Head, close: bool) -> Option<()> {
    let mut out = Chunks(stream.get_ref().try_clone().ok()?);
    write!(out.0, "{}Transfer-Encoding: chunked\r\n{}\r\n", date::start("200 OK")?, connection(close)).ok()?;
    let mut payload = Phase::new(stream, Duration::from_secs(phase::BODY_SECONDS));
    message::pump(&mut payload, head, &mut out)?;
    out.0.write_all(b"0\r\n\r\n").ok()
}

fn reply(out: &mut TcpStream, plan: Plan<'_>, close: bool, head: bool,
         body: &[u8], trailers: &[(String, Vec<u8>)]) -> Option<()> {
    let conn = connection(close);
    let (status, fields, data) = match plan {
        Plan::Empty { status, allow, fields } => {
            let code = match status {
                204 => "204 No Content",
                304 => "304 Not Modified",
                416 => "416 Range Not Satisfiable",
                412 => "412 Precondition Failed",
                404 => "404 Not Found",
                405 => "405 Method Not Allowed",
                501 => "501 Not Implemented",
                _ => return None,
            };
            let mut response = date::start(code)?;
            if let Some(methods) = allow {
                response.push_str("Allow: ");
                response.push_str(methods);
                response.push_str("\r\n");
            }
            response.push_str(conn);
            response.push_str(&fields);
            if status != 204 && status != 304 { response.push_str("Content-Length: 0\r\n"); }
            response.push_str("\r\n");
            return out.write_all(response.as_bytes()).ok();
        }
        Plan::Trailers { trace } => {
            let (declaration, block) = fixture::trace_fields(trace, trailers);
            write!(out, "{}Transfer-Encoding: chunked\r\n{conn}{declaration}\r\n", date::start("200 OK")?).ok()?;
            if !body.is_empty() {
                write!(out, "{:x}\r\n", body.len()).ok()?;
                out.write_all(body).ok()?;
                out.write_all(b"\r\n").ok()?;
            }
            out.write_all(b"0\r\n").ok()?;
            return out.write_all(&block).ok();
        }
        Plan::Echo => ("200 OK", String::new(), body),
        Plan::Fixed { status, fields, data } => (status, fields, data),
        Plan::Stream | Plan::Handoff => return None,
    };
    let response = format!("{}{fields}Content-Length: {}\r\n{conn}\r\n", date::start(status)?, data.len());
    out.write_all(response.as_bytes()).ok()?;
    if !head { out.write_all(data).ok()?; }
    Some(())
}

pub fn listen() -> std::io::Result<()> {
    let listener = TcpListener::bind(ADDRESS)?;
    // The fixture shows the protocol. The library's listener is in room.rs.
    let run = |_: usize| loop {
        match listener.accept() {
            Ok((socket, _)) => { let _ = serve(socket); }
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
            Err(_) => std::thread::sleep(Duration::from_millis(phase::ACCEPT_BACKOFF_MS)),
        }
    };
    phase::start_workers(phase::DEFAULT_WORKERS - 1, || Ok(std::thread::Builder::new()), run, || run(0))
}
