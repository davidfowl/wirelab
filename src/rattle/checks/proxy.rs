//! A server that forwards every request to one origin, for tests/library/proxy.py.
use http11::{ClientOptions, ClientPool, ClientPoolOptions, Proxy, ProxyOptions, Server, ServerOptions};
use std::io::{self, Read};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::time::Duration;

pub fn run(args: Vec<String>) -> io::Result<()> {
    let number = |index: usize| args[index].parse::<u64>().unwrap();
    let limit = Duration::from_millis(number(2));
    let origin = format!("127.0.0.1:{}", number(0));
    let peer = origin.clone();
    let pool = Arc::new(ClientPool::new(&origin, ClientPoolOptions {
        max_connections: number(1) as usize,
        max_wait: Duration::from_millis(number(3)),
        // tests/library/proxy.py sends a reply of more than 2 GiB.
        client: ClientOptions { read_timeout: limit, write_timeout: limit, max_response_body_bytes: 3 << 30, ..ClientOptions::default() },
        ..ClientPoolOptions::default()
    }, move || TcpStream::connect(&peer))?);
    let mut options = ProxyOptions::new("wirelab-test");
    options.own = vec!["X-User".to_owned()];
    let proxy = Proxy::new(pool, options)?;
    // The library takes a port, so ask the system for one that is free.
    let port = TcpListener::bind("127.0.0.1:0")?.local_addr()?.port();
    let server = Server::bind(&format!("127.0.0.1:{port}"), ServerOptions { continue_on_read: true, write_timeout: limit, ..ServerOptions::default() })?;
    println!("{port}");
    // Standard input stays open for as long as the test needs the proxy.
    std::thread::spawn(|| {
        let _ = io::stdin().read_to_end(&mut Vec::new());
        std::process::exit(0);
    });
    server.serve_streaming(|request, body| {
        let mut fields = vec![("X-Forwarded-For".to_owned(), b"192.0.2.7".to_vec())];
        if request.path() == "/user" { fields.push(("X-User".to_owned(), b"ada".to_vec())); }
        proxy.forward(&request, body, fields)
    })
}
