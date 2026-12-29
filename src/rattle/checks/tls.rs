//! The Rattle client over TLS, for conformance/tls/run.py, tests/library/client_tls.py and
//! tests/library/client_hosts_tls.py.
mod async_pool;
mod client_pool;
mod hosts;
mod tasks;

use http11::{ClientConnect, ClientConnectOptions, ClientConnection, ClientHandshake, ClientHandshakeResult, ClientOptions, ClientPool, ClientPoolOptions, ClientRequest, ClientTransport};
use http11_tls::{ClientTls, TlsTransport};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::time::Duration;

const LIMIT: Duration = Duration::from_secs(5);

fn one(tls: &ClientTls, port: &str, host: &str, limit: Duration) -> io::Result<()> {
    let (tls, to) = (tls.clone(), format!("127.0.0.1:{port}"));
    let options = ClientPoolOptions { client: ClientOptions { read_timeout: LIMIT, ..ClientOptions::default() }, ..ClientPoolOptions::default() };
    // An IPv6 address has brackets here only.
    let authority = if host.contains(':') { format!("[{host}]:{port}") } else { format!("{host}:{port}") };
    let pool = ClientPool::new(&authority, options, move || tls.over(TcpStream::connect(&to)?, limit))?;
    let mut request = ClientRequest::new("GET", "/");
    request.close = true;
    match pool.send(&request) {
        Ok(reply) => println!("whole {}", reply.body.len()),
        Err(error) => {
            eprintln!("{error:?}");
            println!("{}", if error.may_have_been_sent() { "cut" } else { "refused" });
        }
    }
    Ok(())
}

// Ask a proxy for a connection to the host first.
fn tunnel(socket: TcpStream, authority: &str) -> io::Result<TcpStream> {
    let options = ClientOptions { read_timeout: LIMIT, write_timeout: LIMIT, ..ClientOptions::default() };
    match ClientConnection::new(socket, authority, options)?.handshake(&ClientHandshake::tunnel(Some("origin.test:443")))? {
        ClientHandshakeResult::Switched(tunnel) => tunnel.into_transport(),
        ClientHandshakeResult::Refused(_) => Err(io::ErrorKind::ConnectionRefused.into()),
    }
}

fn many(args: &[String], threads: bool) -> io::Result<()> {
    let (port, most, options) = hosts::read(args);
    let tls = ClientTls::many(Some(&std::fs::read(&args[args.len() - 1])?))?;
    let connect = hosts::stand_in(port, if args.len() == 7 { args[5].parse().unwrap() } else { 5000 });
    if threads { hosts::drive(Arc::new(tls.hosts(most, options, LIMIT, connect)?)) }
    else { hosts::drive_async(tls.async_hosts(most, options, connect)?) }
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args[0].as_str() {
        // --tls PORT HOST ROOTS SECONDS
        "--tls" => {
            let tls = ClientTls::new(&args[2], Some(&std::fs::read(&args[3])?))?;
            one(&tls, &args[1], &args[2], Duration::from_secs_f64(args[4].parse().unwrap()))
        }
        // Two connections with one client, one with an equal client and one that trusts more.
        "--tls-apart" => {
            let roots = std::fs::read(&args[2])?;
            let more = [roots.as_slice(), std::fs::read(&args[3])?.as_slice()].concat();
            for (roots, times) in [(&roots, 2), (&roots, 1), (&more, 1)] {
                let tls = ClientTls::new("origin.test", Some(roots))?;
                for _ in 0..times { one(&tls, &args[1], "origin.test", LIMIT)?; }
            }
            Ok(())
        }
        // Offer content without waiting until the socket is full, and then the rest with waiting.
        "--full" => {
            let tls = ClientTls::new("origin.test", Some(&std::fs::read(&args[2])?))?;
            let mut to = tls.over(TcpStream::connect(&format!("127.0.0.1:{}", args[1]))?, LIMIT)?;
            let content: Vec<u8> = (0..32usize << 20).map(|i| (i % 251) as u8).collect();
            let mut sent = 0;
            loop {
                let count = to.try_upload(&content[sent..])?;
                if count == 0 { break; }
                sent += count;
            }
            println!("full {}", sent < content.len());
            to.upload_writer()?.write_all(&content[sent..])?;
            to.shutdown_write()?;
            // Unread tickets would turn the end into a reset, and content on its way would be lost.
            let _ = to.read(&mut [0; 100]);
            Ok(())
        }
        "--hosts" => many(&args[1..], true),
        // --async --hosts ... and --async --pool PORT ... tls ROOTS
        "--async" if args[1] == "--hosts" => many(&args[2..], false),
        "--async" => {
            let tls = ClientTls::new("origin.test", Some(&std::fs::read(&args[args.len() - 1])?))?;
            let target = ClientConnect::new("127.0.0.1", args[2].parse().unwrap(), ClientConnectOptions { limit: Duration::from_secs(2), ..ClientConnectOptions::default() })?;
            async_pool::drive(tls.async_pool(&format!("127.0.0.1:{}", args[2]), target, client_pool::options(&args[3..]))?)
        }
        // --pool PORT ... tls|tunnel ROOTS
        "--pool" => {
            let (how, roots) = (args[args.len() - 2].clone(), &args[args.len() - 1]);
            let tls = ClientTls::new("origin.test", Some(&std::fs::read(roots)?))?;
            let authority = format!("127.0.0.1:{}", args[1]);
            let peer = authority.clone();
            let open = move || -> io::Result<TlsTransport> {
                let socket = TcpStream::connect(&peer)?;
                tls.over(if how == "tunnel" { tunnel(socket, &peer)? } else { socket }, LIMIT)
            };
            client_pool::run_over(&authority, &args[2..], open)
        }
        _ => Err(io::ErrorKind::InvalidInput.into()),
    }
}
