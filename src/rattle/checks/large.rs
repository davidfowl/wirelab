//! One exchange with more content than fits in memory, for tests/library/client_large.py.
use http11::{AsyncClientPool, ClientConnection, ClientOptions, ClientPoolOptions, ClientRequest, ClientStreams, ClientUpload};
use std::io::{self, Read, Write};
use std::net::TcpStream;
use std::pin::pin;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::task::{Context, Poll, Wake, Waker};
use std::time::Duration;

// How much is left, and the most it gives at once.
struct Source(usize, usize);

impl Read for Source {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let count = self.0.min(self.1).min(buffer.len());
        buffer[..count].fill(b'x');
        self.0 -= count;
        Ok(count)
    }
}

#[derive(Clone, Default)]
struct Count(Arc<AtomicUsize>);

impl Write for Count {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.fetch_add(bytes.len(), Ordering::SeqCst); Ok(bytes.len()) }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

struct Unpark(std::thread::Thread);
impl Wake for Unpark { fn wake(self: Arc<Self>) { self.0.unpark(); } }

fn wait<T>(future: impl Future<Output = T>) -> T {
    let waker = Waker::from(Arc::new(Unpark(std::thread::current())));
    let mut future = pin!(future);
    loop {
        if let Poll::Ready(value) = future.as_mut().poll(&mut Context::from_waker(&waker)) { return value; }
        std::thread::park();
    }
}

pub fn run(pooled: bool, args: Vec<String>) -> io::Result<()> {
    let number = |index: usize| args[index].parse::<usize>().unwrap();
    let (order, size) = (args[1].as_str(), number(2));
    let limit = Duration::from_secs(100);
    let options = ClientOptions { read_timeout: limit, write_timeout: limit,
        max_request_body_bytes: number(3), max_response_body_bytes: number(4), ..ClientOptions::default() };
    let authority = format!("127.0.0.1:{}", args[0]);
    let count = Count::default();
    let memory = if order == "body" { vec![b'x'; size] } else { Vec::new() };
    let mut request = ClientRequest::new(if matches!(order, "down" | "kept") { "GET" } else { "POST" }, "/");
    request.body = &memory;
    let width = if order == "bytes" { 1 } else { usize::MAX };
    let length = (order == "up").then_some(size);
    let mut kept = 0;
    let status = if pooled {
        let pool = AsyncClientPool::new(&authority, authority.parse().unwrap(), limit, ClientPoolOptions { client: options, ..ClientPoolOptions::default() });
        let streams = ClientStreams {
            source: if matches!(order, "up" | "chunks" | "bytes") { Some(Box::new(Source(size, width))) } else { None }, length,
            sink: if order == "kept" { None } else { Some(Box::new(count.clone())) },
        };
        pool.ok().and_then(|pool| wait(pool.stream(&request, streams)).ok()).map(|reply| { kept = reply.body.len(); reply.status })
    } else {
        let mut sink = count.clone();
        let client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, options);
        client.ok().and_then(|mut client| match order {
            "kept" => client.send(&request).ok().map(|reply| { kept = reply.body.len(); reply.status }),
            "down" | "body" => client.download(&request, &mut sink).ok().map(|reply| reply.status),
            _ => {
                let upload = ClientUpload { source: &mut Source(size, width), length, trailers: None };
                client.upload(&request, upload, &mut sink).ok().map(|reply| reply.status)
            }
        })
    };
    let total = kept + count.0.load(Ordering::SeqCst);
    match status { Some(status) => println!("{status} {total}"), None => println!("failed {total}") }
    // The test looks at our memory first.
    io::stdin().read_line(&mut String::new())?;
    Ok(())
}
