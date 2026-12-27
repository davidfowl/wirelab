//! The conformance origin's application. Decide what to do from the head
//! alone so an Expect request need not send content just to learn its status.
use crate::{Request, Response, conditions, http_date, message::Head, method_table, ranges};

const HEALTH: &[u8] = b"ok\n";

pub enum Ordinary {
    Echo,
    Health,
}

impl Ordinary {
    pub fn handle(self, request: Request) -> Option<Response> {
        match self {
            Self::Echo => Some(Response::new(200, request.body)),
            Self::Health => {
                let mut response = Response::new(200, HEALTH.to_vec());
                for line in [conditions::VALIDATOR, "Accept-Ranges: bytes\r\n", http_date::HEADER] {
                    let (name, value) = line.trim_end().split_once(": ")?;
                    response.headers.push((name.to_owned(), value.as_bytes().to_vec()));
                }
                Some(response)
            }
        }
    }
}

pub enum Plan<'a> {
    Handoff,
    Stream,
    Ordinary(Ordinary),
    Trailers { trace: bool },
    Empty { status: usize, allow: Option<&'static str>, fields: String },
    Fixed { status: &'static str, fields: String, data: &'a [u8] },
}

impl Plan<'_> {
    pub fn buffers_body(&self) -> bool {
        matches!(self, Self::Trailers { .. })
    }

    pub fn early_final(&self) -> bool {
        matches!(self, Self::Empty { status, .. } if *status == 304 || *status >= 400)
    }
}

// The row and column order comes from lean/Methods.lean.
fn resource(path: &str) -> usize {
    match path {
        "/health" | "/authority" | "/status/204" | "/status/205" | "/status/304" => 1,
        "/echo" | "/stream" | "/trailers" => 2,
        "/handoff" => 3,
        _ => 0,
    }
}

fn verb(method: &str) -> usize {
    match method {
        "GET" => 0,
        "HEAD" => 1,
        "POST" => 2,
        "OPTIONS" => 3,
        _ => 4,
    }
}

pub fn prepare(head: &Head) -> Option<Plan<'_>> {
    let path = head.target.split('?').next()?;
    let method = head.method.as_str();
    if method == "CONNECT" || (method == "GET" && path == "/handoff") {
        return Some(Plan::Handoff);
    }

    let row = resource(path);
    let tagged = matches!(path, "/health" | "/status/304");
    let mut status = if path == "*" { 0 } else { method_table::step(row, verb(method)) };
    if status == 0 && matches!(row, 1 | 2) {
        let current = tagged || path == "/authority";
        status = conditions::evaluate(&head.fields, current, tagged, row == 2)?;
    }
    if status != 0 {
        let allow = if matches!(status, 204 | 405) { Some(method_table::allow(row)) } else { None };
        let mut fields = String::new();
        if status == 304 && tagged { fields.push_str(conditions::VALIDATOR); }
        return Some(Plan::Empty { status, allow, fields });
    }

    Some(match (method, path) {
        ("POST", "/stream") => Plan::Stream,
        ("POST", "/echo") => Plan::Ordinary(Ordinary::Echo),
        ("POST", "/trailers") => Plan::Trailers {
            trace: head.willing && head.nominates(b"te") && !head.nominates(b"x-trace"),
        },
        ("OPTIONS", "*") => Plan::Empty {
            status: 204, allow: Some("GET, HEAD, POST, OPTIONS"), fields: String::new(),
        },
        ("GET" | "HEAD", "/status/204") => Plan::Empty {
            status: 204, allow: None, fields: String::new(),
        },
        ("GET" | "HEAD", "/status/205") => Plan::Fixed {
            status: "205 Reset Content", fields: String::new(), data: b"",
        },
        ("GET" | "HEAD", "/authority") => Plan::Fixed {
            status: "200 OK", fields: String::new(), data: head.authority.as_bytes(),
        },
        ("GET" | "HEAD", _) if tagged => health(head),
        _ => Plan::Fixed { status: "404 Not Found", fields: String::new(), data: b"" },
    })
}

// RFC 9110 §§13.2 and 14.2. Evaluate Range only for a GET that passed
// preconditions. HEAD describes the whole representation.
fn health(head: &Head) -> Plan<'static> {
    let size = HEALTH.len();
    let (selected, span, guarded) = if head.method == "GET" {
        ranges::select(&head.fields, size)
    } else { (200, 0..size, false) };
    if selected == 416 {
        return Plan::Empty {
            status: 416, allow: None, fields: format!("Content-Range: bytes */{size}\r\n"),
        };
    }
    if selected != 206 { return Plan::Ordinary(Ordinary::Health); }
    let mut fields = String::from(conditions::VALIDATOR);
    fields.push_str("Accept-Ranges: bytes\r\n");
    if !guarded { fields.push_str(http_date::HEADER); }
    fields.push_str(&format!("Content-Range: bytes {}-{}/{size}\r\n", span.start, span.end - 1));
    Plan::Fixed { status: "206 Partial Content", fields, data: &HEALTH[span] }
}

pub fn field_block(fields: &[(String, Vec<u8>)], trace_only: bool) -> Vec<u8> {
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

pub fn trace_fields(trace: bool, trailers: &[(String, Vec<u8>)]) -> (&'static str, Vec<u8>) {
    let block = if trace { field_block(trailers, true) } else { b"\r\n".to_vec() };
    let declaration = if block.len() > 2 { "Trailer: X-Trace\r\n" } else { "" };
    (declaration, block)
}
