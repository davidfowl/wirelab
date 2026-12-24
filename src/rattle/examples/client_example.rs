use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::io::{self, Write};
use std::net::TcpStream;

fn run() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let port = args.next().ok_or(io::ErrorKind::InvalidInput)?;
    let authority = format!("127.0.0.1:{port}");
    let mut client = ClientConnection::new(TcpStream::connect(authority.as_str())?, &authority, ClientOptions::default())?;
    let mode = args.next().ok_or(io::ErrorKind::InvalidInput)?;
    let mut output = io::stdout();
    let mut index = 0;
    while let Some(method) = args.next() {
        index += 1;
        let target = if mode == "paths" || mode == "expect" { args.next().ok_or(io::ErrorKind::InvalidInput)? }
                     else { format!("/{index}") };
        let mut request = ClientRequest::new(&method, &target);
        request.expect_continue = mode == "expect" && index == 1;
        let payload;
        if mode == "duplex" && method == "POST" {
            payload = (0..8 * 1024 * 1024).map(|i| (i % 251) as u8).collect::<Vec<_>>();
            request.body = &payload;
        } else if method == "POST" { request.body = b"a\x00\xff\r\n"; }
        if mode == "sections" {
            request.headers.push(("X-Test".to_owned(), b"one".to_vec()));
            request.headers.push(("X-Test".to_owned(), b"two".to_vec()));
        }
        let result = client.send(&request)?;
        if mode == "sections" {
            for section in [&result.headers, &result.trailers] {
                for (name, value) in section {
                    write!(output, "{name}:")?;
                    output.write_all(value)?;
                    output.write_all(b"\r\n")?;
                }
                output.write_all(b"\r\n")?;
            }
        }
        writeln!(output, "{} {}", result.status, result.body.len())?;
        output.write_all(&result.body)?;
        if mode == "duplex" || mode == "expect" {
            writeln!(output, "{}", if client.can_send() { "ready" } else { "closed" })?;
        }
        output.flush()?;
    }
    Ok(())
}

fn main() {
    if run().is_err() { std::process::exit(1); }
}
