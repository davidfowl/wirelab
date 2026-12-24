// Observe both calls through the public connection. Never read the cut
// offset or expected answer from the test harness.
use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::io::{self, Write};
use std::net::TcpStream;

fn attempt(client: &mut ClientConnection, method: &str, target: &str, out: &mut impl Write) -> io::Result<()> {
    let result = client.send(&ClientRequest::new(method, target));
    let state = if client.can_send() { "ready" } else { "closed" };
    match result {
        Ok(reply) => {
            writeln!(out, "{} {} {state}", reply.status, reply.body.len())?;
            out.write_all(&reply.body)
        }
        Err(e) if e.kind() == io::ErrorKind::NotConnected => writeln!(out, "refused {state}"),
        Err(_) => writeln!(out, "failed {state}"),
    }
}

pub fn run(port: &str, method: &str, count: usize) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let mut out = io::stdout();
    for _ in 0..count {
        let peer = TcpStream::connect(authority.as_str())?;
        let mut client = ClientConnection::new(peer, &authority, ClientOptions::default())?;
        attempt(&mut client, method, "/1", &mut out)?;
        attempt(&mut client, "GET", "/2", &mut out)?;
        out.flush()?;
    }
    Ok(())
}
