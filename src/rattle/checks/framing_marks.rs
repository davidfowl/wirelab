//! The Rattle server of tests/framing/marks (#352). Each reply says when the
//! handler ran and repeats the method, the target and the body that it saw.
//! An Instant has no number of its own. On Linux its debug form holds the
//! seconds and nanoseconds of CLOCK_MONOTONIC.
use http11::{Request, Response, Server, ServerOptions};
use std::io;
use std::time::Instant;

fn nanoseconds(now: Instant) -> u64 {
    let text = format!("{now:?}");
    let mut numbers = text.split(|c: char| !c.is_ascii_digit()).filter_map(|part| part.parse::<u64>().ok());
    numbers.next().unwrap_or(0) * 1_000_000_000 + numbers.next().unwrap_or(0)
}

fn handle(request: Request) -> Response {
    let mut body = format!("{} {} {} ", nanoseconds(Instant::now()), request.method, request.target).into_bytes();
    body.extend_from_slice(&request.body);
    Response::new(200, body)
}

fn main() -> io::Result<()> {
    let port = std::env::args().nth(1).and_then(|s| s.parse::<u16>().ok()).ok_or(io::ErrorKind::InvalidInput)?;
    Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?.serve(handle)
}
