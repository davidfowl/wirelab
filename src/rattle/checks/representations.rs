// In-memory compatibility checks for the public API. See representations.sh.
use http11::{ClientConnection, ClientOptions, ClientRequest, ClientTransport, Response,
             ServerOptions, ServerProtocol, ServerTransport, TimedRead};
use std::io::{self, Read, Write};
use std::time::Duration;

struct Peer<'a> {
    input: &'a [u8],
    wire: &'a mut Vec<u8>,
}

impl Read for Peer<'_> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.input.read(bytes) }
}

impl Write for Peer<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let n = bytes.len().min(7); // Force short writes, including inside a response payload.
        self.wire.extend_from_slice(&bytes[..n]);
        Ok(n)
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl TimedRead for Peer<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ClientTransport for Peer<'_> {
    type Writer = Vec<u8>;
    fn configure(&self, _: Duration) -> io::Result<()> { Ok(()) }
    fn try_upload(&mut self, _: &[u8]) -> io::Result<usize> { panic!() }
    fn upload_writer(&self) -> io::Result<Self::Writer> { panic!() }
    fn shutdown_write(&self) -> io::Result<()> { panic!() }
}

const OK: &str = "HTTP/1.1 200 OK\r\nDate: ";
const ERROR: &str = "HTTP/1.1 500 Internal Server Error\r\nDate: ";
const TYPE: &str = "Content-Type: text/plain; charset=utf-8\r\n";

fn server() -> ServerProtocol { ServerProtocol::new(ServerOptions::default()).unwrap() }

fn answer(method: &str, negotiate: bool, response: Response, status: &str) -> String {
    let connection = if negotiate { "TE, close\r\nTE: trailers" } else { "close" };
    let input = format!("{method} / HTTP/1.1\r\nHost: test\r\nConnection: {connection}\r\n\r\n");
    let mut wire = Vec::new();
    let mut once = Some(response);
    server().serve_transport(Peer { input: input.as_bytes(), wire: &mut wire },
                             |_| once.take().unwrap()).unwrap();
    assert!(once.is_none());
    let text = String::from_utf8(wire).unwrap();
    let dated = text.strip_prefix(status).unwrap();
    dated[29..].strip_prefix("\r\n").unwrap().to_owned()
}

#[test]
fn static_get_and_head() {
    for method in ["GET", "HEAD"] {
        let text = "café noir";
        let data = if method == "GET" { text } else { "" };
        let response = Response::static_text(200, text);
        assert!(response.body.is_empty());
        let actual = answer(method, false, response, OK);
        assert_eq!(actual, format!("{TYPE}Connection: close\r\nContent-Length: 10\r\n\r\n{data}"));
        assert_eq!(actual, answer(method, false, Response::text(200, text), OK));
    }
}

#[test]
fn static_trailers_match_owned() {
    for text in ["", "abcdefghij"] {
        for negotiated in [true, false] {
            let render = |mut response: Response| {
                response.trailers.push(("X-Note".into(), b"one".to_vec()));
                response.trailers.push(("X-Note".into(), b"two".to_vec()));
                answer("GET", negotiated, response, OK)
            };
            let got = render(Response::static_text(200, text));
            assert_eq!(got, render(Response::text(200, text)));
            if negotiated {
                let chunk = if text.is_empty() { "" } else { "a\r\nabcdefghij\r\n" };
                assert_eq!(got, format!("{TYPE}Connection: close\r\nTransfer-Encoding: chunked\r\nTrailer: X-Note\r\n\r\n{chunk}0\r\nX-Note: one\r\nX-Note: two\r\n\r\n"));
            } else {
                assert_eq!(got, format!("{TYPE}Connection: close\r\nContent-Length: {}\r\n\r\n{text}", text.len()));
            }
        }
    }
}

#[test]
fn mixed_body_refused_before_output() {
    for mut response in [Response::static_text(200, "abc"), Response::stream(200, Some(3), |_| panic!())] {
        response.body.push(b'x');
        assert_eq!(answer("GET", false, response, ERROR), "Connection: close\r\nContent-Length: 0\r\n\r\n");
    }
}

#[test]
fn implicit_field_counts() {
    // Date, Connection, Content-Length and Content-Type consume four slots.
    for n in [96, 97] {
        let mut response = Response::static_text(200, "x");
        response.headers = vec![("X".into(), b"a".to_vec()); n];
        let got = answer("GET", false, response, if n == 96 { OK } else { ERROR });
        assert_eq!(got.matches("X: a\r\n").count(), if n == 96 { n } else { 0 });
    }
}

#[test]
fn duplex_owns_the_upload() {
    let input = b"POST / HTTP/1.1\r\nHost: test\r\nContent-Length: 3\r\nConnection: close\r\n\r\nabc";
    let mut wire = Vec::new();
    server().serve_transport_streaming(Peer { input, wire: &mut wire }, |_, body| {
        let mut first = [0];
        body.read_exact(&mut first).unwrap();
        assert_eq!(first[0], b'a');
        Response::duplex(200, |stream| {
            let mut last = [0; 2];
            stream.read_exact(&mut last)?;
            stream.write(&last)
        })
    }).unwrap();
    assert!(wire.starts_with(OK.as_bytes()));
    assert_eq!(&wire[OK.len() + 29..], b"\r\nConnection: close\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nbc\r\n0\r\n\r\n");
}

#[test]
fn rejected_pipeline_keeps_transport_pristine() {
    let mut wire = Vec::new();
    let input = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc";
    let peer = Peer { input, wire: &mut wire };
    let mut client = ClientConnection::new(peer, "test", ClientOptions::default()).unwrap();
    let mut batch = [ClientRequest::new("HEAD", "/1"), ClientRequest::new("GET", "/2")];
    batch[1].headers.push(("Host".into(), b"other".to_vec()));
    assert_eq!(client.pipeline(&batch, |_| panic!()).unwrap_err().kind(), io::ErrorKind::InvalidInput);
    assert!(client.can_send());
    batch[1].headers.clear();
    let mut bodies = Vec::new();
    client.pipeline(&batch, |response| { bodies.push(response.body); Ok(()) }).unwrap();
    assert_eq!(bodies, [Vec::new(), b"abc".to_vec()]);
    drop(client);
    assert_eq!(wire, b"HEAD /1 HTTP/1.1\r\nHost: test\r\n\r\nGET /2 HTTP/1.1\r\nHost: test\r\n\r\n");
}

#[test]
fn selection_is_checked_before_serving() {
    use http11::HeaderSelection;
    for names in [&[""][..], &["bad name"], &["x:a"], &["X-Note", "x-note"]] {
        assert!(HeaderSelection::new(names).is_err());
    }
    assert!(HeaderSelection::new(&["X"; 101]).is_err());
    assert!(HeaderSelection::new(&[&"x".repeat(8192)]).is_err());
}

#[test]
fn selected_values_are_owned_ordered_and_distinct_from_trailers() {
    let input = b"POST http://a.test/echo?q HTTP/1.1\r\nHost: other.test\r\nTransfer-Encoding: chunked\r\nX-Note: one\r\nX-Other: skip\r\nx-NOTE:\r\n\r\n3\r\nabc\r\n0\r\nX-Note: end\r\n\r\nGET / HTTP/1.1\r\nHost: b.test\r\nConnection: close\r\n\r\n";
    let mut wire = Vec::new();
    let mut saved = Vec::new();
    let plan = http11::HeaderSelection::new(&["HOST", "x-note", "x-missing"]).unwrap();
    server().serve_transport_selected(Peer { input, wire: &mut wire }, &plan, |req| {
        assert!(req.values("X-Other").is_err());
        assert!(req.values("connection").is_err());
        assert!(req.values("x-Missing").unwrap().next().is_none());
        assert_eq!(req.values("host").unwrap().next().unwrap(), req.authority.as_bytes());
        if saved.is_empty() {
            assert_eq!(req.authority, "a.test");
            assert_eq!(req.path(), "/echo");
            assert_eq!(req.body, b"abc");
            assert!(req.values("X-NOTE").unwrap().eq([&b"one"[..], &b""[..]]));
            assert_eq!(req.trailers, [("x-note".into(), b"end".to_vec())]);
        }
        saved.push(req.into_selected());
        Response::static_text(200, "done")
    }).unwrap();
    assert_eq!(saved.len(), 2);
    assert_eq!(saved[0], [("host".into(), b"a.test".to_vec()), ("x-note".into(), b"one".to_vec()),
                          ("x-note".into(), Vec::new())]);
    assert_eq!(saved[1], [("host".into(), b"b.test".to_vec())]);
}

#[test]
fn empty_projection_still_negotiates_trailers_and_closure() {
    let input = b"GET / HTTP/1.1\r\nHost: test\r\nConnection: TE, close\r\nTE: trailers\r\n\r\n";
    let mut wire = Vec::new();
    server().serve_transport_selected(Peer { input, wire: &mut wire }, &http11::HeaderSelection::none(), |req| {
        assert!(req.into_selected().is_empty());
        let mut response = Response::static_text(200, "abc");
        response.trailers.push(("X-Note".into(), b"end".to_vec()));
        response
    }).unwrap();
    assert!(wire.ends_with(b"Connection: close\r\nTransfer-Encoding: chunked\r\nTrailer: X-Note\r\n\r\n3\r\nabc\r\n0\r\nX-Note: end\r\n\r\n"));
}

#[test]
fn skipped_lines_count_toward_the_same_limit() {
    for (count, status) in [(99, "200"), (100, "431")] {
        let input = format!("GET / HTTP/1.1\r\nHost: test\r\n{}\r\n", "X: y\r\n".repeat(count));
        let mut wire = Vec::new();
        let mut called = false;
        let peer = Peer { input: input.as_bytes(), wire: &mut wire };
        server().serve_transport_selected(peer, &http11::HeaderSelection::none(), |_| {
            called = true;
            Response::static_text(200, "ok")
        });
        assert_eq!(called, count == 99);
        assert!(wire.starts_with(format!("HTTP/1.1 {status} ").as_bytes()));
    }
}

#[test]
fn path_selection_is_checked_before_serving() {
    use http11::HeaderSelection;
    for path in ["", "*", "echo", "/echo?q", "/echo#fragment", "/a b", "/%", "/%00"] {
        assert!(HeaderSelection::none().for_path(path, &[]).is_err());
    }
    let long = format!("/{}", "a".repeat(8192));
    assert!(HeaderSelection::none().for_path(&long, &[]).is_err());
    assert!(HeaderSelection::none().for_path("/a", &["x", "X"]).is_err());
    let plan = HeaderSelection::none().for_path("/a", &["x"]).unwrap();
    assert!(plan.for_path("/a", &["y"]).is_err());
}

#[test]
fn path_selection_is_per_message_and_replaces_the_fallback() {
    let plan = http11::HeaderSelection::new(&["X-Default"]).unwrap()
        .for_path("/b", &["X-B"]).unwrap()
        .for_path("/a", &["X-A", "X-Missing", "Host"]).unwrap()
        .for_path("/", &[]).unwrap();
    let targets = ["http://a.test/a?q", "/b", "/A", "/a/", "/%61", "/?a", "/a"];
    let mut input = String::new();
    for target in targets {
        input.push_str(&format!("GET {target} HTTP/1.1\r\nHost: test\r\nX-A: one\r\nX-B: two\r\nx-a: three\r\nX-Default: d\r\n\r\n"));
    }
    let mut wire = Vec::new();
    let mut seen = 0;
    server().serve_transport_selected(Peer { input: input.as_bytes(), wire: &mut wire }, &plan, |req| {
        match seen {
            0 | 6 => {
                assert_eq!(req.path(), "/a");
                assert!(req.values("X-B").is_err());
                assert!(req.values("X-Default").is_err());
                assert!(req.values("X-Missing").unwrap().next().is_none());
                let host = if seen == 0 { "a.test" } else { "test" };
                assert!(req.values("host").unwrap().eq([host.as_bytes()]));
                assert!(req.values("X-A").unwrap().eq([&b"one"[..], &b"three"[..]]));
                assert_eq!(req.into_selected().len(), 3);
            }
            1 => {
                assert_eq!(req.path(), "/b");
                assert!(req.values("X-A").is_err());
                assert!(req.values("X-Default").is_err());
                assert_eq!(req.into_selected(), [("x-b".into(), b"two".to_vec())]);
            }
            2..=4 => {
                assert!(req.values("X-A").is_err());
                assert_eq!(req.into_selected(), [("x-default".into(), b"d".to_vec())]);
            }
            5 => {
                assert_eq!(req.path(), "/");
                assert!(req.values("X-Default").is_err());
                assert!(req.into_selected().is_empty());
            }
            _ => panic!(),
        }
        seen += 1;
        Response::static_text(200, "ok")
    }).unwrap();
    assert_eq!(seen, targets.len());
}

fn exchange(protocol: &ServerProtocol, endpoints: &http11::Endpoints, input: &[u8]) -> String {
    let mut wire = Vec::new();
    protocol.serve_transport_endpoints(Peer { input, wire: &mut wire }, endpoints).unwrap();
    String::from_utf8(wire).unwrap()
}

#[test]
fn endpoint_registration_is_checked() {
    use http11::Endpoints;
    assert!(Endpoints::new().max_concurrent(0).is_err());
    for (method, path) in [("", "/"), ("GE T", "/"), ("CONNECT", "/"), ("GET", "/a?q"), ("POST", "/%xx")] {
        assert!(Endpoints::new().buffered(method, path, &[], 0, None, |_| panic!()).is_err());
    }
    assert!(Endpoints::new().buffered("GET", "/", &["Bad Name"], 0, None, |_| panic!()).is_err());
    assert!(Endpoints::new().streaming("POST", "/", &[], 4, Some(0), |_, _| panic!()).is_err());
    let routes = Endpoints::new().buffered("GET", "/", &[], 0, None, |_| panic!()).unwrap();
    assert!(routes.streaming("GET", "/", &[], 4, None, |_, _| panic!()).is_err());
}

#[test]
fn endpoints_share_method_path_decision_and_only_reserve_buffered_bytes() {
    let budget = http11::RequestBodyBudget::new(8);
    let protocol = ServerProtocol::new(ServerOptions {
        max_body_bytes: 8, body_budget: Some(budget.clone()), ..ServerOptions::default()
    }).unwrap();
    let buffered = budget.clone();
    let streamed = budget.clone();
    let routes = http11::Endpoints::new()
        .buffered("POST", "/a", &["X-A", "Host"], 4, None, move |req| {
            assert!(req.values("X-B").is_err());
            assert!(req.values("X-A").unwrap().eq([&b"one"[..], &b"two"[..]]));
            assert!(req.values("Host").unwrap().eq([&b"test"[..]]));
            assert_eq!(req.body, b"abc");
            assert_eq!(buffered.available(), if req.trailers.is_empty() { 5 } else { 4 });
            Response::static_text(200, "buffered")
        }).unwrap()
        .streaming("PUT", "/a", &["X-B"], 3, Some(1), move |req, body| {
            assert_eq!(streamed.available(), 8);
            assert!(req.values("X-A").is_err());
            assert!(req.values("X-B").unwrap().eq([&b"yes"[..]]));
            assert!(req.body.is_empty() && req.trailers.is_empty());
            assert_eq!(body.content_length(), None);
            body.drain().unwrap();
            assert!(body.is_complete() && body.trailers().unwrap().len() == 1);
            Response::static_text(200, "streamed")
        }).unwrap();
    let headers = "Host: test\r\nX-A: one\r\nX-B: yes\r\nx-a: two\r\n";
    let chunks = "Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n3\r\nabc\r\n0\r\nX-End: yes\r\n\r\n";
    let input = format!("POST http://test/a?q HTTP/1.1\r\n{headers}{chunks}\
                         PUT /a HTTP/1.1\r\n{headers}{chunks}\
                         GET /a HTTP/1.1\r\n{headers}\r\n\
                         POST /a HTTP/1.1\r\n{headers}Content-Length: 3\r\n\r\nabc");
    let wire = exchange(&protocol, &routes, input.as_bytes());
    assert_eq!(wire.matches(OK).count(), 3);
    assert!(wire.contains("bufferedHTTP/1.1 200 ") && wire.contains("streamedHTTP/1.1 404 "));
    assert!(wire.ends_with("buffered"));
    assert_eq!(budget.available(), 8);
}

#[test]
fn endpoints_preserve_validation_and_reject_before_continue() {
    let protocol = ServerProtocol::new(ServerOptions { max_body_bytes: 4, ..ServerOptions::default() }).unwrap();
    let routes = http11::Endpoints::new().max_concurrent(1).unwrap()
        .buffered("POST", "/small", &[], 2, Some(1), |_| panic!()).unwrap()
        .streaming("POST", "/stream", &[], 8, None, |_, body| {
            assert!(body.drain().is_err());
            Response::new(200, Vec::new())
        }).unwrap();
    for (path, head, status) in [
        ("/small", "Content-Length: 3", 413), ("/stream", "Content-Length: 5", 413),
        ("/missing", "Content-Length: 1", 404), ("/missing", "Transfer-Encoding: chunked", 404),
        ("/small", "Host: duplicate", 400), ("/missing", "Content-Length: x", 400),
    ] {
        let input = format!("POST {path} HTTP/1.1\r\nHost: test\r\nExpect: 100-continue\r\n{head}\r\n\r\n");
        let wire = exchange(&protocol, &routes, input.as_bytes());
        assert!(wire.starts_with(&format!("HTTP/1.1 {status} ")));
        assert!(!wire.contains("100 Continue") && wire.contains("Connection: close"));
    }
    for path in ["/small", "/stream"] {
        let input = format!("POST {path} HTTP/1.1\r\nHost: test\r\nTransfer-Encoding: chunked\r\n\r\n2\r\nab\r\n3\r\ncde\r\n0\r\n\r\n");
        let wire = exchange(&protocol, &routes, input.as_bytes());
        assert!(wire.starts_with("HTTP/1.1 413 "));
    }
}

// Reenter from the final flush to sample the grants while output still
// belongs to the first exchange. The failed flush must return them all.
struct DuringFlush<'a> {
    peer: Peer<'a>,
    probe: &'a dyn Fn(),
}

impl Read for DuringFlush<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.peer.read(dst) }
}

impl TimedRead for DuringFlush<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for DuringFlush<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl Write for DuringFlush<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> { self.peer.write(src) }
    fn flush(&mut self) -> io::Result<()> {
        (self.probe)();
        Err(io::ErrorKind::BrokenPipe.into())
    }
}

#[test]
fn permits_and_credits_span_output_and_roll_back_on_failure() {
    for max in [1, 2] {
        let budget = http11::RequestBodyBudget::new(4);
        let protocol = ServerProtocol::new(ServerOptions {
            max_body_bytes: 4, body_budget: Some(budget.clone()), ..ServerOptions::default()
        }).unwrap();
        let routes = http11::Endpoints::new().max_concurrent(max).unwrap()
            .buffered("POST", "/held", &[], 3, Some(1), |_| Response::static_text(200, "held")).unwrap()
            .buffered("POST", "/other", &[], 3, Some(1), |_| Response::static_text(200, "other")).unwrap();
        let input = b"POST /held HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n1\r\na\r\n0\r\n\r\n";
        let post = |path, length| {
            let head = format!("POST /{path} HTTP/1.1\r\nHost: x\r\nExpect: 100-continue\r\nContent-Length: {length}\r\n\r\na");
            exchange(&protocol, &routes, head.as_bytes())
        };
        let granted = "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 ";
        let refused = "HTTP/1.1 503 ";
        let called = std::cell::Cell::new(false);
        let probe = || {
            called.set(true);
            assert_eq!(budget.available(), 1);
            assert!(post("held", 1).starts_with(refused));
            assert!(post("other", 2).starts_with(refused));
            assert!(post("other", 1).starts_with(if max == 1 { refused } else { granted }));
            assert_eq!(budget.available(), 1);
        };
        let mut wire = Vec::new();
        let transport = DuringFlush { peer: Peer { input, wire: &mut wire }, probe: &probe };
        assert!(protocol.serve_transport_endpoints(transport, &routes).is_none());
        assert!(called.get() && wire.ends_with(b"held"));
        assert_eq!(budget.available(), 4);
        assert!(post("held", 1).starts_with(granted));
        assert!(post("other", 1).starts_with(granted));
        assert_eq!(budget.available(), 4);
    }
}

#[test]
fn field_multiplicity_precedes_continue_but_follows_protocol_checks() {
    use http11::Endpoints;
    assert!(Endpoints::new().required("POST", "/", "Bad Name", 3, None, |_, _| panic!()).is_err());
    let routes = Endpoints::new()
        .required("POST", "/single", "X-Trace", 3, None, |_, _| panic!()).unwrap()
        .optional("POST", "/optional", "x-trace", 3, None, |_, _| panic!()).unwrap();
    let duplicate = "X-Trace: a\r\nx-TRACE: a\r\n";
    for (path, fields, length, status) in [
        ("single", "", 3, 400),
        ("single", duplicate, 3, 400),
        ("optional", duplicate, 3, 400),
        ("single", "", 4, 413),
    ] {
        let input = format!("POST /{path} HTTP/1.1\r\nHost: test\r\n{fields}Expect: 100-continue\r\nContent-Length: {length}\r\n\r\n");
        let wire = exchange(&server(), &routes, input.as_bytes());
        assert!(wire.starts_with(&format!("HTTP/1.1 {status} ")));
        assert!(!wire.contains("100 Continue") && wire.contains("Connection: close"));
    }
}

#[test]
fn borrowed_fields_and_query_are_scoped_to_one_message() {
    let routes = http11::Endpoints::new()
        .required("POST", "/single", "X-Trace", 3, None, |req, value| {
            assert_eq!(req.path(), "/single");
            assert_eq!(req.raw_query(), Some("a=%20+?b"));
            assert_eq!(value, b"one,two");
            assert_eq!(req.trailers, &[("x-trace".to_owned(), b"late".to_vec())]);
            assert_eq!(req.body(), b"abc");
            let ptr = req.body().as_ptr();
            let body = req.into_body();
            assert_eq!(ptr, body.as_ptr());
            Response::new(200, body)
        }).unwrap()
        .optional("GET", "/optional", "X-Trace", 0, None, |req, value| {
            if req.raw_query() == Some("") {
                assert_eq!(value, Some(&b""[..]));
            } else {
                assert_eq!(req.raw_query(), None);
                assert_eq!(value, None);
            }
            Response::static_text(200, "ok")
        }).unwrap()
        .repeated("GET", "/many", "x-trace", 0, None, |req, values| {
            if req.raw_query().is_none() {
                assert_eq!(values, &[b"a".to_vec(), b"b".to_vec(), b"a".to_vec()]);
            } else {
                assert!(values.is_empty());
            }
            Response::static_text(200, "ok")
        }).unwrap();
    let input = b"POST /single?a=%20+?b HTTP/1.1\r\nHost: test\r\nX-Trace: one,two\r\n\
                  Transfer-Encoding: chunked\r\nTrailer: X-Trace\r\n\r\n3\r\nabc\r\n0\r\nX-Trace: late\r\n\r\n\
                  GET /optional? HTTP/1.1\r\nHost: test\r\nX-Trace:\r\n\r\n\
                  GET /optional HTTP/1.1\r\nHost: test\r\n\r\n\
                  GET /many HTTP/1.1\r\nHost: test\r\nX-Trace: a\r\nx-TRACE: b\r\nx-trace: a\r\n\r\n\
                  GET /many?empty HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
    let wire = exchange(&server(), &routes, input);
    assert_eq!(wire.matches(OK).count(), 5);
    assert!(wire.contains("\r\n\r\nabcHTTP/1.1 200 "));
}

#[test]
fn borrowed_host_and_connection_preserve_protocol_semantics() {
    let routes = http11::Endpoints::new()
        .required("GET", "/host", "Host", 0, None, |req, host| {
            assert_eq!(host, req.authority.as_bytes());
            assert_eq!(host, b"origin");
            Response::static_text(200, "ok")
        }).unwrap()
        .required("GET", "/close", "Connection", 0, None, |_, value| {
            assert_eq!(value, b"close");
            Response::static_text(200, "ok")
        }).unwrap();
    let input = b"GET http://origin/host HTTP/1.1\r\nHost: field\r\n\r\n\
                  GET /close HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
    let wire = exchange(&server(), &routes, input);
    assert_eq!(wire.matches(OK).count(), 2);
    assert_eq!(wire.matches("Connection: close\r\n").count(), 1);
}

#[test]
fn fixed_text_uses_normal_head_and_connection_policy() {
    let routes = http11::Endpoints::new()
        .fixed_text("GET", "/", "hello", 0, None).unwrap()
        .fixed_text("HEAD", "/", "hello", 0, None).unwrap();
    let input = b"HEAD / HTTP/1.1\r\nHost: test\r\n\r\n\
                  GET / HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n";
    let wire = exchange(&server(), &routes, input);
    assert_eq!(wire.matches(OK).count(), 2);
    assert_eq!(wire.matches(TYPE).count(), 2);
    assert_eq!(wire.matches("Content-Length: 5\r\n").count(), 2);
    assert_eq!(wire.matches("Connection: close\r\n").count(), 1);
    assert_eq!(wire.matches("hello").count(), 1);
    assert!(wire.ends_with("\r\n\r\nhello"));
}

// Limit one transport read without changing the reader's actual capacity.
// Width one splits every CRLF. A full-width read also contains a successor.
struct Fragmented<'a> {
    peer: Peer<'a>,
    width: usize,
}

impl Read for Fragmented<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let n = dst.len().min(self.width);
        self.peer.read(&mut dst[..n])
    }
}

impl Write for Fragmented<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> { self.peer.write(src) }
    fn flush(&mut self) -> io::Result<()> { self.peer.flush() }
}

impl TimedRead for Fragmented<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Fragmented<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

#[test]
fn field_names_values_and_trailers_survive_refills() {
    let protocol = server();
    // Exercise both sides of the fixed name buffer, including reuse after
    // a longer name and a trailer from a distinct message section.
    for n in [31, 32, 33] {
        let name = "A".repeat(n);
        let lower = name.to_ascii_lowercase();
        let plan = http11::HeaderSelection::new(&[&name]).unwrap();
        let input = format!("POST / HTTP/1.1\r\nHost: one\r\n{name}: first\r\n{}: ignored\r\n{lower}:\r\n\
                             Transfer-Encoding: chunked\r\n\r\n0\r\n{name}: last\r\n\r\n\
                             GET /next HTTP/1.1\r\nHost: two\r\n{name}: next\r\nConnection: close\r\n\r\n",
                            "Z".repeat(40));
        for width in 1..=input.len() {
            let mut wire = Vec::new();
            let mut saved = Vec::new();
            let peer = Peer { input: input.as_bytes(), wire: &mut wire };
            protocol.serve_transport_selected(Fragmented { peer, width }, &plan, |req| {
                if saved.is_empty() {
                    assert_eq!(req.trailers, [(lower.clone(), b"last".to_vec())]);
                } else {
                    assert_eq!(req.path(), "/next");
                    assert!(req.trailers.is_empty());
                }
                saved.push(req.into_selected());
                Response::static_text(200, "ok")
            }).unwrap();
            assert_eq!(saved.len(), 2);
            assert_eq!(saved[0], [(lower.clone(), b"first".to_vec()), (lower.clone(), Vec::new())]);
            assert_eq!(saved[1], [(lower.clone(), b"next".to_vec())]);
        }
    }
}

#[test]
fn ignored_field_still_uses_the_wire_line_limit() {
    let protocol = server();
    let plan = http11::HeaderSelection::none();
    for n in [4096, 8192, 8193] {
        let input = format!("GET / HTTP/1.1\r\nHost: one\r\nX: {}\r\nConnection: close\r\n\r\n", "a".repeat(n - 3));
        for width in [1, 4096, 8192, input.len()] {
            let mut wire = Vec::new();
            let mut called = false;
            let peer = Peer { input: input.as_bytes(), wire: &mut wire };
            protocol.serve_transport_selected(Fragmented { peer, width }, &plan, |req| {
                called = true;
                assert!(req.into_selected().is_empty());
                Response::static_text(200, "ok")
            });
            assert_eq!(called, n <= 8192);
            let status = if called { "200" } else { "400" };
            assert!(wire.starts_with(format!("HTTP/1.1 {status} ").as_bytes()));
        }
    }
}
