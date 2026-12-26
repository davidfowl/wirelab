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
