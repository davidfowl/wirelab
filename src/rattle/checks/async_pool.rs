//! The pool without waiting threads, driven like client_pool.rs.
use crate::tasks::Tasks;
use http11::{AsyncClientPool, ClientExchange, ClientOptions, ClientPoolError, ClientPoolOptions, ClientRequest};
use std::io;
use std::sync::Arc;
use std::time::Duration;

// Send this content and expect it back.
async fn echo(path: String, body: Vec<u8>, exchange: ClientExchange) {
    match exchange.await {
        Ok(reply) if reply.status == 200 && reply.body != body => println!("{path} changed"),
        Ok(reply) => println!("{path} {}", reply.status),
        Err(_) => println!("{path} failed"),
    }
}

async fn report(path: String, exchange: ClientExchange) {
    match exchange.await {
        Ok(reply) => println!("{path} {}", reply.status),
        Err(ClientPoolError::Full) => println!("{path} full"),
        Err(ClientPoolError::Closed) => println!("{path} refused"),
        Err(ClientPoolError::Failed(_)) => println!("{path} failed"),
    }
}

// The path can name the request, for tests/library/client_interrupt.py.
fn start(pool: &AsyncClientPool, path: &str) -> ClientExchange {
    let big = if path.starts_with("/big") { vec![0; 4 << 20] } else { Vec::new() };
    let mut request = ClientRequest::new(if big.is_empty() { "GET" } else { "POST" }, path);
    request.body = &big;
    pool.send(&request)
}

pub fn run(port: &str, args: Vec<String>) -> io::Result<()> {
    let number = |index: usize| args[index].parse::<u64>().unwrap();
    let limit = Duration::from_secs(2);
    let options = ClientPoolOptions {
        max_connections: number(0) as usize,
        idle_timeout: Duration::from_millis(number(1)),
        max_wait: Duration::from_millis(number(2)),
        client: ClientOptions { read_timeout: limit, write_timeout: limit, ..ClientOptions::default() },
    };
    let authority = format!("127.0.0.1:{port}");
    let pool = Arc::new(AsyncClientPool::new(&authority, authority.parse().unwrap(), limit, options)?);
    let tasks = Tasks::default();
    let worker = { let tasks = tasks.clone(); std::thread::spawn(move || tasks.run()) };
    let mut closers = Vec::new();
    loop {
        let mut line = String::new();
        if io::stdin().read_line(&mut line)? == 0 { break; }
        let line = line.trim_end().to_owned();
        match line.split_once(' ') {
            Some(("send", path)) => tasks.spawn(report(path.to_owned(), start(&pool, path))),
            Some(("post", path)) => {
                let mut request = ClientRequest::new("POST", path);
                request.body = b"ok";
                tasks.spawn(report(path.to_owned(), pool.send(&request)));
            }
            Some(("echo", path)) => {
                let body: Vec<u8> = (0..16u32 << 20).map(|n| (n % 251) as u8).collect();
                let mut request = ClientRequest::new("POST", path);
                request.body = &body;
                let exchange = pool.send(&request);
                tasks.spawn(echo(path.to_owned(), body.clone(), exchange));
            }
            // The test decides when to give up, so nobody ever polls this one.
            Some(("drop", path)) => {
                let exchange = start(&pool, path);
                let mut next = String::new();
                io::stdin().read_line(&mut next)?;
                drop(exchange);
                println!("{path} cancelled");
            }
            None if line == "close" => {
                // The next line has to find it closed. Only the test's own wait blocks.
                pool.close();
                let pool = pool.clone();
                closers.push(std::thread::spawn(move || { pool.wait_closed(); println!("closed"); }));
            }
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
    }
    tasks.finish();
    worker.join().unwrap();
    for closer in closers { closer.join().unwrap(); }
    Ok(())
}
