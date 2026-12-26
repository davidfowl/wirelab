// Compiled only into a temporary single-threaded rustc executable.
include!("alloc.rs");

use crate::{message, phase::Phase, RequestBody, TimedRead};
use std::io::{self, BufReader};
use std::time::Duration;

impl TimedRead for &[u8] {
    fn read_timeout(&self, _: Duration) -> io::Result<()> { Ok(()) }
}

static CHUNK: AtomicUsize = AtomicUsize::new(0);
static START: AtomicUsize = AtomicUsize::new(0);
static END: AtomicUsize = AtomicUsize::new(0);

pub fn chunk(n: usize) { CHUNK.store(n, Relaxed); }
pub fn enter(n: usize) { START.store(n, Relaxed); }
pub fn leave(n: usize) { END.store(n, Relaxed); }

fn collect(data: &[u8], width: usize, expected: &[(String, Vec<u8>)]) -> [usize; 7] {
    let mut reader = BufReader::with_capacity(width, data);
    let head = message::read_head(&mut reader, b"POST /echo HTTP/1.1", None).unwrap();
    let source = Phase::new(&mut reader, Duration::from_secs(30));
    let mut input = RequestBody::new(source, &head, 4096);
    let mut body = Vec::new();
    let mut trailers = Vec::new();
    chunk(0);
    enter(0);
    leave(0);

    let (alloc, grow, bytes) = snapshot();
    assert!(input.collect_into(&mut body, &mut trailers));
    let (a, g, b) = snapshot();
    let held = input.chunks.raw.capacity();
    assert!(input.is_complete());
    drop(input);
    let result = [a - alloc, g - grow, b - bytes, CHUNK.load(Relaxed),
                  START.load(Relaxed), END.load(Relaxed), held];

    let mut line = Vec::new();
    assert_eq!(message::line(&mut reader, &mut line, message::LINE_WIRE), Some(true));
    assert_eq!(line, b"GET /next HTTP/1.1");
    let next = message::read_head(&mut reader, &line, None).unwrap();
    assert_eq!(next.target, "/next");
    assert_eq!(body, b"abc");
    assert_eq!(trailers, expected);
    result
}

pub fn run() {
    let variant = std::env::args().nth(1).unwrap();
    let pad = "x".repeat(4096);
    for (case, fields) in [
        ("fixed", vec![]),
        ("empty", vec![]),
        ("tiny", vec![("X", "y")]),
        ("echo", vec![("X-Note", "end")]),
        ("wide_trailer", vec![("X-Pad", pad.as_str()), ("X-Note", "end")]),
    ] {
        let mut data = String::from("Host: example.org\r\nX-Trace: one\r\nx-trace: two\r\n");
        if case == "fixed" {
            data.push_str("Content-Length: 3\r\n\r\nabc");
        } else {
            data.push_str("Transfer-Encoding: chunked\r\n");
            if !fields.is_empty() {
                let names: Vec<_> = fields.iter().map(|(k, _)| *k).collect();
                data.push_str(&format!("Trailer: {}\r\n", names.join(", ")));
            }
            data.push_str("\r\n3\r\nabc\r\n0\r\n");
            for (k, v) in &fields { data.push_str(&format!("{k}: {v}\r\n")); }
            data.push_str("\r\n");
        }
        data.push_str("GET /next HTTP/1.1\r\nHost: example.org\r\n\r\n");
        let expected: Vec<_> = fields.into_iter().map(|(k, v)| (k.to_ascii_lowercase(), v.as_bytes().to_vec())).collect();
        for width in [8192, 1] {
            let sample = || collect(data.as_bytes(), width, &expected);
            let first = sample();
            for _ in 1..64 { assert_eq!(sample(), first); }
            let [alloc, grow, bytes, chunk, start, end, held] = first;
            if case == "fixed" {
                assert_eq!([chunk, start, end, held], [0; 4]);
            } else {
                assert!(chunk > 0 && end >= start);
                if variant == "before" {
                    assert_eq!((start, held), (0, chunk));
                } else {
                    assert_eq!((start, held), (chunk, 0));
                }
            }
            println!("{variant},{case},{width},64,{alloc},{grow},{bytes},{chunk},{start},{end},{held}");
        }
    }
}
