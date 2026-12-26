#[cfg(feature = "contracts")]
use upgrade as upgrade_table;
#[cfg(not(feature = "contracts"))]
mod upgrade_table;
// Rattle Rust dialect. Keep I/O separate from field and framing decisions.
mod literal_table;
mod capability;
mod date;
mod http_date;
mod date_gate_table;
mod client;
mod handoff;
#[cfg(feature = "contracts")]
use grant as gate;
#[cfg(not(feature = "contracts"))]
mod gate;
mod guard;
#[cfg(feature = "contracts")]
use chain as coding_table;
#[cfg(not(feature = "contracts"))]
mod coding_table;
mod codings;
mod extensions;
mod expectations;
mod invitation_table;
mod message;
mod phase;
use phase::{Phase, MAX_REQUESTS};
mod method_table;
mod conditions;
mod ranges;
mod range_gate_table;
mod tag_table;
mod condition_table;
mod version_table;
#[cfg(feature = "contracts")]
use lines as line_table;
#[cfg(not(feature = "contracts"))]
mod line_table;
mod extension_table;
mod policy;
mod target;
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

fn method_reply(out: &mut TcpStream, status: usize, resource: usize, close: bool, tagged: bool) -> Option<()> {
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
    let mut fields=date::start(code)?;
    if status==405 || status==204 {
        fields.push_str("Allow: ");
        fields.push_str(method_table::allow(resource));
        fields.push_str("\r\n");
    }
    if close { fields.push_str("Connection: close\r\n"); }
    if status==416 { fields.push_str("Content-Range: bytes */3\r\n"); }
    if status==304 && tagged { fields.push_str(conditions::VALIDATOR); }
    if status!=204 && status!=304 { fields.push_str("Content-Length: 0\r\n"); }
    fields.push_str("\r\n");
    out.write_all(fields.as_bytes()).ok()
}

fn field_block(fields: &[(String, Vec<u8>)], trace_only: bool) -> Vec<u8> {
    let mut out = Vec::new();
    for (name, value) in fields {
        if !trace_only || name == "x-trace" {
            out.extend_from_slice(name.as_bytes());
            out.push(b':');
            out.extend_from_slice(value);
            out.extend_from_slice(b"\r\n");
        }
    }
    out.extend_from_slice(b"\r\n");
    out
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
                    return crate::date::reject(stream.get_mut(), message::overlong_status(&line));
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
        let mut over = false;
        let Some(h) = message::read_head_reporting(&mut head, &line, None, Some(handoff::PROTOCOL), &mut over) else {
            if head.timed_out { return None; }
            if over { return crate::date::reject(stream.get_mut(), "431 Request Header Fields Too Large"); }
            return crate::date::reject(stream.get_mut(), "400 Bad Request");
        };
        if h.too_large {
            return crate::date::reject(stream.get_mut(), "413 Content Too Large");
        }
        let error = capability::request_error(h.mode, h.unsupported);
        if error == 400 {
            return crate::date::reject(stream.get_mut(), "400 Bad Request");
        }
        if error == 501 {
            return crate::date::reject(stream.get_mut(), "501 Not Implemented");
        }
        if h.refused_expectation {
            return crate::date::reject(stream.get_mut(), "417 Expectation Failed");
        }
        if h.misdirected {
            return crate::date::reject(stream.get_mut(), "421 Misdirected Request");
        }
        let path = h.target.split('?').next()?;
        if h.method == "CONNECT" || (h.method == "GET" && path == "/handoff") {
            return handoff::serve(&mut stream, &h, index + 1 == MAX_REQUESTS);
        }
        let resource = match path {
            "/health" | "/authority" | "/status/204" | "/status/205" | "/status/304" => 1,
            "/echo" | "/stream" | "/trailers" => 2,
            "/handoff" => 3,
            _ => 0,
        };
        let verb = match h.method.as_str() {
            "GET" => 0, "HEAD" => 1, "POST" => 2, "OPTIONS" => 3, _ => 4,
        };
        let mut routing = if path=="*" { 0 } else { method_table::step(resource,verb) };
        let tagged = path=="/health" || path=="/status/304";
        if routing==0 && (resource==1 || resource==2) {
            let Some(status) = conditions::evaluate(&h.fields,path,tagged,resource==2) else {
                return date::reject(stream.get_mut(), "400 Bad Request");
            };
            routing=status;
        }
        let (selected,span,guarded)=if routing==0 && tagged && h.method=="GET" {
            ranges::select(&h.fields,3)
        } else { (200,0..3,false) };
        if selected==416 { routing=416; }
        if h.expect && (h.mode == policy::Mode::Chunks || h.size > 0) {
            if routing==304 || routing>=400 { return method_reply(stream.get_mut(), routing, resource, true, tagged); }
            stream
                .get_mut()
                .write_all(b"HTTP/1.1 100 Continue\r\n\r\n")
                .ok()?;
        }
        if routing==0 && h.method == "POST" && path == "/stream" {
            let close = h.close || index + 1 == MAX_REQUESTS;
            let mut out = Chunks(stream.get_ref().try_clone().ok()?);
            let extra = if close { "Connection: close\r\n" } else { "" };
            write!(out.0, "{}Transfer-Encoding: chunked\r\n{}\r\n", date::start("200 OK")?, extra).ok()?;
            message::pump(&mut Phase::new(stream, Duration::from_secs(phase::BODY_SECONDS)), &h, &mut out)?;
            out.0.write_all(b"0\r\n\r\n").ok()?;
            if close { return Some(()); }
            continue;
        }
        let mut body = Vec::new();
        let mut payload = Phase::new(stream, Duration::from_secs(phase::BODY_SECONDS));
        let mut over = false;
        let pumped = if routing==0 && h.method=="POST" && (path=="/echo" || path=="/trailers") {
            message::pump_reporting(&mut payload, &h, &mut body, message::MAX_BODY, &mut over)
        } else {
            message::pump_reporting(&mut payload, &h, &mut std::io::sink(), message::MAX_BODY, &mut over)
        };
        let Some(trailers) = pumped else {
            if payload.timed_out { return None; }
            if over { return crate::date::reject(stream.get_mut(), "431 Request Header Fields Too Large"); }
            return crate::date::reject(stream.get_mut(), "400 Bad Request");
        };
        let close = h.close || index + 1 == MAX_REQUESTS;
        let conn = if close { "Connection: close\r\n" } else { "" };
        if routing!=0 {
            method_reply(stream.get_mut(),routing,resource,close,tagged)?;
            if close { return Some(()); }
            continue;
        }
        if h.method == "POST" && path == "/trailers" {
            let block = if h.willing && h.nominates(b"te") && !h.nominates(b"x-trace") {
                field_block(&trailers, true)
            } else { b"\r\n".to_vec() };
            let declaration = if block.len()>2 { "Trailer: X-Trace\r\n" } else { "" };
            let out=stream.get_mut();
            write!(out,"{}Transfer-Encoding: chunked\r\n{}{}\r\n",date::start("200 OK")?,conn,declaration).ok()?;
            if !body.is_empty() {
                write!(out,"{:x}\r\n",body.len()).ok()?;
                out.write_all(&body).ok()?;
                out.write_all(b"\r\n").ok()?;
            }
            out.write_all(b"0\r\n").ok()?;
            out.write_all(&block).ok()?;
            if close { return Some(()); }
            continue;
        }
        if h.method == "OPTIONS" && path == "*" {
            let head = format!(
                "{}Allow: GET, HEAD, POST, OPTIONS\r\n{}\r\n",
                date::start("204 No Content")?, conn
            );
            stream.get_mut().write_all(head.as_bytes()).ok()?;
            if close {
                return Some(());
            }
            continue;
        }
        if (h.method == "GET" || h.method == "HEAD") && path == "/status/204" {
            let status = "204 No Content";
            let head = format!("{}{}\r\n", date::start(status)?, conn);
            stream.get_mut().write_all(head.as_bytes()).ok()?;
            if close {
                return Some(());
            }
            continue;
        }
        let mut status = "200 OK";
        let mut data: &[u8] = b"ok\n";
        if (h.method == "GET" || h.method == "HEAD") && path == "/status/205" {
            status = "205 Reset Content";
            data = b"";
        } else if (h.method == "GET" || h.method == "HEAD") && path == "/authority" {
            data = h.authority.as_bytes();
        } else if h.method == "POST" && path == "/echo" {
            data = &body;
        } else if !tagged || (h.method != "HEAD" && h.method != "GET") {
            status = "404 Not Found";
            data = b"";
        }

        let mut extra=String::new();
        if tagged {
            extra.push_str(conditions::VALIDATOR);
            extra.push_str("Accept-Ranges: bytes\r\n");
            if selected!=206 || !guarded { extra.push_str(http_date::HEADER); }
        }
        if selected==206 {
            status="206 Partial Content";
            extra.push_str(&format!("Content-Range: bytes {}-{}/{}\r\n",span.start,span.end-1,data.len()));
            data=&data[span];
        }
        let head = format!("{}{}Content-Length: {}\r\n{}\r\n",date::start(status)?,extra,data.len(),conn);
        stream.get_mut().write_all(head.as_bytes()).ok()?;
        if h.method != "HEAD" {
            stream.get_mut().write_all(data).ok()?;
        }
        if close {
            return Some(());
        }
    }
    Some(())
}

fn print_policy() {
    use policy::{Mode, Role, Transfer, Length};
    for r in [Role::Request, Role::Response, Role::NoBody, Role::Handoff] {
        for t in [Transfer::Absent, Transfer::Chunked, Transfer::Other, Transfer::Invalid] {
            for l in [Length::Absent, Length::Valid, Length::Invalid] {
                let name = match policy::select(r,t,l) {
                    Mode::Empty => "Empty", Mode::Fixed => "Fixed", Mode::Chunks => "Chunks",
                    Mode::Eof => "Eof", Mode::Switch => "Switch", Mode::Reject => "Reject",
                };
                println!("{}",name);
            }
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.get(1).is_some_and(|s| s=="request") {
        if client::request_once(&args[1..]).is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 2 && args[1] == "policy" { print_policy(); return; }
    if args.get(1).is_some_and(|s| s=="range") {
        if args.len()!=5 || client::get_range(&args[2],&args[3],&args[4]).is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 3 && (args[1] == "upload" || args[1] == "trailers") {
        if client::upload(&args[2],args[1] == "trailers").is_none() { std::process::exit(1); }
        return;
    }
    if args.len() == 4 && args[1] == "handoff" {
        if handoff::client(&args[2], &args[3]).is_none() { std::process::exit(1); }
        return;
    }
    let download = args.len() == 2 && args[1] == "download";
    let fields = if args.len() > 2 && args[1] == "pipeline-sections" {
        client::Fields::Both
    } else if args.len() > 2 && args[1] == "pipeline-fields" {
        client::Fields::Headers
    } else {
        client::Fields::None
    };
    let pipeline = !matches!(fields, client::Fields::None) || (args.len() > 2 && args[1] == "pipeline");
    if pipeline || download || (args.len() > 2 && args[1] == "exchange") {
        let methods = [String::from("GET")];
        if client::exchange(if download { &methods } else { &args[2..] }, download, pipeline, fields).is_none() {
            std::process::exit(1);
        }
        return;
    }
    if args.len() == 3 && args[1] == "probe" {
        client::probe(&args[2]).unwrap();
        return;
    }
    let listener = TcpListener::bind(ADDRESS).unwrap();
    phase::serve(
        &listener,
        phase::DEFAULT_WORKERS,
        &phase::AddressLimit::new(0),
        Duration::from_millis(phase::ACCEPT_BACKOFF_MS),
        // The fixture never marks a connection idle, so none closes early.
        |socket, _| serve(socket),
    ).unwrap();
}
