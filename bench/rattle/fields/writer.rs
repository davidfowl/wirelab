// Compare only the value scan. Use the public reader, handler and serializer,
// including allocation of the owned field. No network or idle-slot waits.
use http11::{Response, ServerOptions, ServerProtocol, ServerTransport, TimedRead};
use std::io::{self, Read, Write};
use std::time::{Duration, Instant};

struct Peer<'a> {
    request: &'static [u8],
    response: &'a mut Vec<u8>,
}

impl Read for Peer<'_> {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.request.read(bytes) }
}

impl Write for Peer<'_> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.response.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

impl TimedRead for Peer<'_> {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

impl ServerTransport for Peer<'_> {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

fn exchange(server: &ServerProtocol, value: &[u8], wire: &mut Vec<u8>, valid: bool) {
    wire.clear();
    let peer = Peer {
        request: b"GET / HTTP/1.1\r\nHost: example.org\r\nConnection: close\r\n\r\n",
        response: wire,
    };
    server.serve_transport(peer, |_| {
        let mut response = Response::new(200, Vec::new());
        response.headers.push(("X".to_owned(), value.to_vec()));
        response
    }).unwrap();
    let ok: &[u8] = b"HTTP/1.1 200 OK\r\nDate: ";
    let failure: &[u8] = b"HTTP/1.1 500 Internal Server Error\r\nDate: ";
    let start = if valid { ok } else { failure };
    assert!(wire.starts_with(start));
    // Date varies with UTC. Match all bytes after its 29 octets.
    let mut rest = &wire[start.len() + 29..];
    if valid {
        rest = rest.strip_prefix(b"\r\nX: ").unwrap();
        rest = rest.strip_prefix(value).unwrap();
    }
    assert_eq!(rest, b"\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
}

fn main() {
    let server = ServerProtocol::new(ServerOptions::default()).unwrap();
    let mut wire = Vec::with_capacity(8400);
    let count = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    if count == 0 {
        let mut cases = 0usize;
        for n in (0..=65).chain(127..=145).chain(4095..=4111) {
            let mut data = vec![b'x'; n];
            exchange(&server, &data, &mut wire, true);
            cases += 1;
            for i in 0..n {
                // At the wide cutoff check every lane of the first and
                // last complete blocks and all possible tail positions.
                if n >= 4095 && i >= 16 && i + 31 < n { continue; }
                for b in 0..=255 {
                    data[i] = b;
                    exchange(&server, &data, &mut wire, b == 9 || (32..=126).contains(&b));
                    cases += 1;
                }
                data[i] = b'x';
            }
        }
        println!("{cases} response field checks passed");
        return;
    }
    println!("width,count,response_bytes,elapsed_ns");
    for width in [0usize, 3, 8, 15, 16, 25, 32, 64, 128, 1024, 2048, 4095, 4096, 4097, 8189] {
        let mut data = vec![b'x'; width];
        for i in (7..width).step_by(27) { data[i] = 9; }
        for _ in 0..256 { exchange(&server, &data, &mut wire, true); }
        let start = Instant::now();
        for _ in 0..count { exchange(&server, &data, &mut wire, true); }
        println!("{width},{count},{},{}", wire.len(), start.elapsed().as_nanos());
    }
}
