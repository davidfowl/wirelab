// Same in-memory transport and byte checks on both builds.
use http11::{ClientConnection, ClientOptions, ClientRequest, ClientTransport, Response,
             ServerProtocol, ServerOptions, ServerTransport, TimedRead};
use std::io::{self, Read, Write};
use std::time::{Duration, Instant};

struct Peer<'a> {
    input: &'a [u8],
    output: &'a mut Vec<u8>,
}

impl Read for Peer<'_> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.input.read(dst) }
}

impl Write for Peer<'_> {
    fn write(&mut self, src: &[u8]) -> io::Result<usize> {
        self.output.extend_from_slice(src);
        Ok(src.len())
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

const GET: &[u8] = b"GET / HTTP/1.1\r\nHost: test\r\n\r\n";
const REPLY: &[u8] = b"HTTP/1.1 200 OK\r\nX: a\r\nX: b\r\nContent-Length: 3\r\n\r\nabc";

fn pipeline(batch: &[ClientRequest<'_>], input: &[u8], wire: &mut Vec<u8>, valid: bool) {
    wire.clear();
    let peer = Peer { input, output: wire };
    let mut client = ClientConnection::new(peer, "test", ClientOptions::default()).unwrap();
    let mut received = 0;
    let result = client.pipeline(batch, |response| {
        assert_eq!(response.status, 200);
        assert_eq!(response.body, b"abc");
        assert_eq!(response.headers.len(), 3);
        assert_eq!(response.headers[0].0, "x");
        assert_eq!(response.headers[0].1, b"a");
        assert_eq!(response.headers[1].1, b"b");
        received += 1;
        Ok(())
    });
    if valid {
        result.unwrap();
        assert_eq!(received, batch.len());
    } else {
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::InvalidInput);
        assert_eq!(received, 0);
    }
    assert!(client.can_send());
}

fn repeat(bytes: &[u8], count: usize) -> Vec<u8> {
    let mut out = Vec::new();
    for _ in 0..count { out.extend_from_slice(bytes); }
    out
}

fn control() {
    let mut batch = Vec::new();
    for _ in 0..16 {
        let mut request = ClientRequest::new("GET", "/");
        request.headers.push(("X".into(), vec![b'a'; 4096 - GET.len() - 5]));
        batch.push(request);
    }
    let mut wire = Vec::new();
    pipeline(&batch, &repeat(REPLY, 16), &mut wire, true);
    assert_eq!(wire.len(), 65536);
    batch[15].headers[0].1.push(b'a');
    pipeline(&batch, &[], &mut wire, false);
    assert!(wire.is_empty());
    batch[15].headers.clear();
    batch[15].headers.push(("Host".into(), b"test".to_vec()));
    pipeline(&batch, &[], &mut wire, false);
    assert!(wire.is_empty());
}

fn serve(server: &ServerProtocol, method: &str, input: &[u8], suffix: &[u8], wire: &mut Vec<u8>) {
    wire.clear();
    let peer = Peer { input, output: wire };
    server.serve_transport(peer, |request| {
        assert_eq!(request.method, method);
        assert_eq!(request.path(), "/");
        assert_eq!(request.authority, "test");
        if method == "POST" {
            Response::new(200, request.body)
        } else {
            Response::static_text(200, "Hello World!")
        }
    }).unwrap();
    let prefix = b"HTTP/1.1 200 OK\r\nDate: ";
    assert!(wire.starts_with(prefix));
    assert_eq!(&wire[prefix.len() + 29..], suffix);
}

fn measure(name: &str, count: usize, mut action: impl FnMut()) {
    for _ in 0..128 { action(); }
    let start = Instant::now();
    for _ in 0..count { action(); }
    println!("{name} {count} {}", start.elapsed().as_nanos());
}

fn trailers(server: &ServerProtocol) {
    let mut wire = Vec::new();
    for text in ["", "abc"] {
        wire.clear();
        let peer = Peer {
            input: b"GET / HTTP/1.1\r\nHost: test\r\nConnection: TE, close\r\nTE: trailers\r\n\r\n",
            output: &mut wire,
        };
        server.serve_transport(peer, |_| {
            let mut reply = Response::static_text(200, text);
            reply.trailers.push(("X-Note".into(), b"end".to_vec()));
            reply
        }).unwrap();
        let chunk = if text.is_empty() { "" } else { "3\r\nabc\r\n" };
        let expected = format!("Transfer-Encoding: chunked\r\nTrailer: X-Note\r\n\r\n{chunk}0\r\nX-Note: end\r\n\r\n");
        assert!(wire.ends_with(expected.as_bytes()));
    }
}

fn main() {
    let count = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    control();
    let mut wire = Vec::with_capacity(1024);
    for width in [1usize, 16] {
        let mut batch = Vec::new();
        for _ in 0..width { batch.push(ClientRequest::new("GET", "/")); }
        let reply = repeat(REPLY, width);
        let expected = repeat(GET, width);
        measure(if width == 1 { "one" } else { "sixteen" }, count, || {
            pipeline(&batch, &reply, &mut wire, true);
            assert_eq!(wire, expected);
        });
    }
    let server = ServerProtocol::new(ServerOptions::default()).unwrap();
    trailers(&server);
    for method in ["GET", "HEAD", "POST"] {
        let mut input = format!("{method} / HTTP/1.1\r\nHost: test\r\nConnection: close\r\n");
        let mut suffix = String::new();
        if method == "POST" {
            input.push_str("Content-Length: 3\r\n\r\nabc");
            suffix.push_str("\r\nConnection: close\r\nContent-Length: 3\r\n\r\nabc");
        } else {
            input.push_str("\r\n");
            suffix.push_str("\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\nContent-Length: 12\r\n\r\n");
            if method == "GET" { suffix.push_str("Hello World!"); }
        }
        measure(method, count, || serve(&server, method, input.as_bytes(), suffix.as_bytes(), &mut wire));
    }
}
