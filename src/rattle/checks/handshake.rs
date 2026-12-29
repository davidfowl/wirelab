// One handshake for tests/library/client_handshake.py, and requests through a forward proxy
// for comparison/forward_proxies. They report what the caller sees.
use http11::{ClientConnection, ClientHandshake, ClientHandshakeResult, ClientOptions, ClientRequest, Fields};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::time::Duration;

fn print(out: &mut Vec<u8>, fields: &Fields) {
    for (name, value) in fields {
        out.extend_from_slice(name.as_bytes());
        out.push(b':');
        out.extend_from_slice(value);
        out.push(b'\n');
    }
    out.push(b'\n');
}

pub fn run(args: &[String]) -> io::Result<()> {
    let [port, wait, kind, target, protocol, fields @ ..] = args else { return Err(io::ErrorKind::InvalidInput.into()); };
    let wait = Duration::from_millis(wait.parse().unwrap());
    let socket = TcpStream::connect(format!("127.0.0.1:{port}").as_str())?;
    let options = ClientOptions { read_timeout: wait, ..ClientOptions::default() };
    let mut client = ClientConnection::new(socket, "origin.test", options)?;
    let mut request = if kind == "connect" { ClientHandshake::tunnel(Some(target)) } else { ClientHandshake::upgrade(target, protocol) };
    for pair in fields.chunks(2) { request.headers.push((pair[0].clone(), pair[1].clone().into_bytes())); }
    let mut out = Vec::new();
    match client.handshake(&request) {
        Err(_) if client.can_send() => {
            let reply = client.send(&ClientRequest::new("GET", "/after"))?;
            out.extend_from_slice(format!("invalid then {}\n", reply.status).as_bytes());
        }
        Err(_) => std::process::exit(1),
        Ok(ClientHandshakeResult::Refused(reply)) => {
            out.extend_from_slice(format!("refused {}\n", reply.status).as_bytes());
            print(&mut out, &reply.headers);
            print(&mut out, &reply.trailers);
            out.extend_from_slice(&reply.body);
        }
        Ok(ClientHandshakeResult::Switched(mut channel)) => {
            out.extend_from_slice(format!("switched {}\n", channel.status).as_bytes());
            print(&mut out, &channel.headers);
            channel.write_all(b"ping")?;
            let mut answer = [0; 4];
            channel.read_exact(&mut answer)?;
            out.extend_from_slice(&answer);
        }
    }
    io::stdout().write_all(&out)
}

/// One request to each authority in turn, on one connection to the proxy.
pub fn proxied(args: &[String]) -> io::Result<()> {
    let [port, method, target, body, name, value, authorities @ ..] = args else { return Err(io::ErrorKind::InvalidInput.into()); };
    let socket = TcpStream::connect(format!("127.0.0.1:{port}").as_str())?;
    let mut client = ClientConnection::new(socket, "proxy.test", ClientOptions::default())?;
    let mut out = Vec::new();
    for authority in authorities {
        let mut request = ClientRequest::new(method, target);
        request.forward_authority = Some(authority);
        request.body = body.as_bytes();
        if !name.is_empty() { request.headers.push((name.clone(), value.clone().into_bytes())); }
        let reply = client.send(&request)?;
        out.extend_from_slice(format!("{} {}\n", reply.status, reply.body.len()).as_bytes());
        print(&mut out, &reply.headers);
        out.extend_from_slice(&reply.body);
        if !client.can_send() { break; }
    }
    io::stdout().write_all(&out)
}
