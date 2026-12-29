//! The pool without waiting threads, driven like client_pool.rs.
use crate::client_pool::{verdict, Content};
use crate::tasks::Tasks;
use http11::{AsyncClientPool, ClientExchange, ClientOptions, ClientPoolOptions, ClientRequest, ClientResume, ClientStreams};
use std::io::{self, Read, Write};
use std::sync::{Arc, Mutex};
use std::time::Duration;

// Send this content and expect it back.
async fn echo(path: String, body: Vec<u8>, exchange: ClientExchange) {
    match exchange.await {
        Ok(reply) if reply.status == 200 && reply.body != body => println!("{path} changed"),
        Ok(reply) => println!("{path} {}", reply.status),
        Err(error) => println!("{path} {}", verdict(&error)),
    }
}

async fn report(path: String, (exchange, flow): (ClientExchange, Option<Shared>)) {
    match exchange.await {
        Ok(reply) if is_download(&path) => println!("{path} {} {}", reply.status, flow.unwrap().lock().unwrap().content.seen()),
        Ok(reply) => println!("{path} {}", reply.status),
        Err(error) => println!("{path} {}", verdict(&error)),
    }
}

// The content of a stream. A path that begins with /late waits until the test says go.
struct Flow { content: Content, held: bool }

type Shared = Arc<Mutex<Flow>>;

struct End(Shared);

impl Read for End {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        let mut flow = self.0.lock().unwrap();
        if flow.held && flow.content.at > 0 { return Err(io::ErrorKind::WouldBlock.into()); }
        let most = if flow.held { dst.len().min(1000) } else { dst.len() };
        flow.content.read(&mut dst[..most])
    }
}

impl Write for End {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        let mut flow = self.0.lock().unwrap();
        if flow.held { return Err(io::ErrorKind::WouldBlock.into()); }
        // Take a part of it, as a destination may.
        flow.content.write(&bytes[..bytes.len().min(5000)])
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

fn is_download(path: &str) -> bool { ["/down", "/latedown", "/badsink"].iter().any(|it| path.starts_with(it)) }

// The path can name the request, for tests/library/client_interrupt.py.
fn start(pool: &AsyncClientPool, path: &str) -> (ClientExchange, Option<Shared>) {
    let up = ["/up", "/lateup", "/badsource"].iter().any(|it| path.starts_with(it));
    if up || is_download(path) {
        let flow = Arc::new(Mutex::new(Flow { content: Content::new(path), held: path.starts_with("/late") }));
        let end = End(flow.clone());
        let streams = if up {
            let length = path.starts_with("/upfixed").then(|| flow.lock().unwrap().content.size);
            ClientStreams { source: Some(Box::new(end)), length, sink: None }
        } else { ClientStreams { sink: Some(Box::new(end)), ..ClientStreams::default() } };
        return (pool.stream(&ClientRequest::new(if path.starts_with("/upput") { "PUT" } else if up { "POST" } else { "GET" }, path), streams), Some(flow));
    }
    let big = if path.starts_with("/big") { vec![0; 4 << 20] } else { Vec::new() };
    let mut request = ClientRequest::new(if big.is_empty() { "GET" } else { "POST" }, path);
    request.body = &big;
    (pool.send(&request), None)
}

pub fn run(port: &str, args: Vec<String>) -> io::Result<()> {
    let number = |index: usize| args[index].parse::<u64>().unwrap();
    let limit = Duration::from_secs(2);
    let options = ClientPoolOptions {
        max_connections: number(0) as usize,
        idle_timeout: Duration::from_millis(number(1)),
        max_wait: Duration::from_millis(number(2)),
        send_idempotent_again: args.get(3).is_some_and(|word| word == "again"),
        client: ClientOptions { read_timeout: limit, write_timeout: limit, ..ClientOptions::default() },
    };
    let authority = format!("127.0.0.1:{port}");
    let pool = Arc::new(AsyncClientPool::new(&authority, authority.parse().unwrap(), limit, options)?);
    let tasks = Tasks::default();
    let worker = { let tasks = tasks.clone(); std::thread::spawn(move || tasks.run()) };
    let mut closers = Vec::new();
    let mut flows: Vec<(String, ClientResume, Shared)> = Vec::new();
    loop {
        let mut line = String::new();
        if io::stdin().read_line(&mut line)? == 0 { break; }
        let line = line.trim_end().to_owned();
        match line.split_once(' ') {
            Some(("send", path)) => {
                let started = start(&pool, path);
                if let Some(flow) = &started.1 { flows.push((path.to_owned(), started.0.resumer(), flow.clone())); }
                tasks.spawn(report(path.to_owned(), started));
            }
            // nudge resumes a caller that still has to wait.
            Some((order @ ("go" | "nudge"), path)) => {
                let (_, resume, flow) = flows.iter().find(|it| it.0 == path).unwrap();
                flow.lock().unwrap().held = order == "nudge";
                resume.resume();
            }
            Some(("post", path)) => {
                let mut request = ClientRequest::new(if path.starts_with("/put") { "PUT" } else { "POST" }, path);
                request.body = b"ok";
                tasks.spawn(report(path.to_owned(), (pool.send(&request), None)));
            }
            Some(("echo", path)) => {
                let body: Vec<u8> = (0..16u32 << 20).map(|n| (n % 251) as u8).collect();
                let mut request = ClientRequest::new(if path.starts_with("/put") { "PUT" } else { "POST" }, path);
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
                println!("{path} dropped");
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
