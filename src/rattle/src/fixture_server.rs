//! The blocking fixture host owns its TCP listener. Ordinary requests run
//! through the same ServerProtocol session as a public application (#323).
use crate::{date, fixture::{self, Plan, Ordinary}, handoff, message, phase::{self, Phase},
            policy, Dispatch, ServerOptions, ServerProtocol};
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

fn serve(protocol: &ServerProtocol, socket: TcpStream) -> Option<()> {
    // Send small payloads without waiting for an ACK of the response head.
    socket.set_nodelay(true).ok()?;
    let mut reader = BufReader::new(socket);
    let outcome = protocol.serve_planned(&mut reader, prepare, Ordinary::handle);
    phase::finish_output(reader.get_mut(), Duration::from_millis(phase::DRAIN_MILLIS));
    outcome
}

// Special wire tests own their exact output (including reasons, chunk
// boundaries and trailers) or take over the stream. They finish one exchange.
// The session owns iteration and the single request budget across all routes.
fn prepare(stream: &mut BufReader<TcpStream>, h: &message::Head, close: bool)
    -> Option<Dispatch<Ordinary>> {
    let plan = fixture::prepare(h);
    if let Some(Plan::Ordinary(route)) = plan { return Some(Dispatch::Read(route)); }

    // Output programs the socket with the time left on each ordinary
    // write. A special reply must not inherit the preceding reply's clock.
    stream.get_ref().set_write_timeout(Some(Duration::from_secs(WRITE_SECONDS))).ok()?;
    let Some(plan) = plan else {
        date::reject(stream.get_mut(), "400 Bad Request")?;
        return Some(Dispatch::Finished);
    };
    if matches!(plan, Plan::Handoff) {
        handoff::serve(stream, h, close)?;
        return Some(Dispatch::Finished);
    }
    if h.expect && (h.mode == policy::Mode::Chunks || h.size > 0) {
        // RFC 9110 §10.1.1. The fixture can refuse a conditional upload
        // before granting it. The unread body prevents reuse (RFC 9112 §9.3).
        if plan.early_final() {
            reply(stream.get_mut(), plan, true, h.method == "HEAD", &[], &[])?;
            return Some(Dispatch::Finished);
        }
        stream.get_mut().write_all(b"HTTP/1.1 100 Continue\r\n\r\n").ok()?;
    }
    if matches!(plan, Plan::Stream) {
        stream_echo(stream, h, close)?;
    } else {
        let mut body = Vec::new();
        let mut payload = Phase::new(stream, Duration::from_secs(phase::BODY_SECONDS));
        let mut over = false;
        let pumped = if plan.buffers_body() {
            message::pump_reporting(&mut payload, h, &mut body, message::MAX_BODY, &mut over)
        } else {
            message::pump_reporting(&mut payload, h, &mut std::io::sink(), message::MAX_BODY, &mut over)
        };
        let Some(trailers) = pumped else {
            if payload.timed_out { return None; }
            let status = if over { "431 Request Header Fields Too Large" } else { "400 Bad Request" };
            date::reject(stream.get_mut(), status)?;
            return Some(Dispatch::Finished);
        };
        reply(stream.get_mut(), plan, close, h.method == "HEAD", &body, &trailers)?;
    }
    Some(Dispatch::Answered)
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
        Plan::Fixed { status, fields, data } => (status, fields, data),
        Plan::Ordinary(_) | Plan::Stream | Plan::Handoff => return None,
    };
    let response = format!("{}{fields}Content-Length: {}\r\n{conn}\r\n", date::start(status)?, data.len());
    out.write_all(response.as_bytes()).ok()?;
    if !head { out.write_all(data).ok()?; }
    Some(())
}

pub fn listen() -> std::io::Result<()> {
    let protocol = ServerProtocol::new(ServerOptions {
        write_timeout: Duration::from_secs(WRITE_SECONDS),
        upgrade_protocol: Some("fixture/1".to_owned()),
        tunnel_authority: Some("localhost:18092".to_owned()),
        ..ServerOptions::default()
    })?;
    let listener = TcpListener::bind(ADDRESS)?;
    // The fixture shows the protocol. The library's listener is in room.rs.
    let run = |_: usize| loop {
        match listener.accept() {
            Ok((socket, _)) => { let _ = serve(&protocol, socket); }
            Err(error) if error.kind() == std::io::ErrorKind::Interrupted => {}
            Err(_) => std::thread::sleep(Duration::from_millis(phase::ACCEPT_BACKOFF_MS)),
        }
    };
    phase::start_workers(phase::DEFAULT_WORKERS - 1, || Ok(std::thread::Builder::new()), run, || run(0))
}
