//! One pool driven by lines on standard input. tests/library/client_pool.py is the peer.
use http11::{ClientOptions, ClientPool, ClientPoolError, ClientPoolOptions, ClientRequest, ClientTransport, TimedRead};
use std::io::{self, BufRead, Read, Write};
use std::net::TcpStream;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

// Lets every close through once the test says so.
#[derive(Default)]
struct Release { given: Mutex<bool>, changed: Condvar }

/// Says that it is closing, and stays open until the test lets it.
struct Held { inner: TcpStream, release: Arc<Release> }

impl Drop for Held {
    fn drop(&mut self) {
        let given = self.release.given.lock().unwrap();
        if !*given { println!("closing"); }
        // The socket itself closes when this returns.
        let _given = self.release.changed.wait_while(given, |given| !*given).unwrap();
    }
}

impl Read for Held {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.inner.read(dst) }
}

impl TimedRead for Held {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { TimedRead::read_timeout(&self.inner, timeout) }
}

impl Write for Held {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.inner.write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.inner.flush() }
}

impl ClientTransport for Held {
    type Writer = TcpStream;
    fn configure(&self, timeout: Duration) -> io::Result<()> { self.inner.configure(timeout) }
    fn write_wait(&self, timeout: Duration) -> io::Result<()> { self.inner.write_wait(timeout) }
    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> { self.inner.try_upload(bytes) }
    fn upload_writer(&self) -> io::Result<TcpStream> { self.inner.upload_writer() }
    fn unread(&self) -> io::Result<bool> { self.inner.unread() }
    fn shutdown_write(&self) -> io::Result<()> { ClientTransport::shutdown_write(&self.inner) }
    fn abort_upload(writer: &TcpStream) { TcpStream::abort_upload(writer); }
}

fn send<T: ClientTransport>(pool: &ClientPool<T>, method: &str, path: &str) {
    // The path can name the request, for tests/library/client_interrupt.py.
    let big = if path.starts_with("/big") { vec![0; 4 << 20] } else { Vec::new() };
    let mut request = ClientRequest::new(if big.is_empty() && !path.starts_with("/expect") { method } else { "POST" }, path);
    if request.method == "POST" { request.body = if big.is_empty() { b"ok" } else { &big }; }
    request.expect_continue = path.starts_with("/expect");
    // One call per line, so that threads do not mix their lines.
    match pool.send(&request) {
        Ok(reply) => println!("{path} {}", reply.status),
        Err(ClientPoolError::Full) => println!("{path} full"),
        Err(ClientPoolError::Closed) => println!("{path} refused"),
        Err(ClientPoolError::Failed(_)) => println!("{path} failed"),
    }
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
    let peer = authority.clone();
    let release = Arc::new(Release::default());
    if args.get(3).is_some_and(|stream| stream == "held") {
        let held = release.clone();
        let open = move || Ok(Held { inner: TcpStream::connect(&peer)?, release: held.clone() });
        return serve(&ClientPool::new(&authority, options, open)?, &release);
    }
    serve(&ClientPool::new(&authority, options, move || TcpStream::connect(&peer))?, &release)
}

fn serve<T: ClientTransport + Send>(pool: &ClientPool<T>, release: &Release) -> io::Result<()> {
    std::thread::scope(|scope| {
        for line in io::stdin().lock().lines() {
            let line = line?;
            match line.split_once(' ') {
                Some(("send", path)) => { let path = path.to_owned(); scope.spawn(move || send(pool, "GET", &path)); }
                Some(("post", path)) => { let path = path.to_owned(); scope.spawn(move || send(pool, "POST", &path)); }
                None if line == "close" => {
                    // The next line has to find it closed. Only the waiting is on a thread.
                    pool.close();
                    scope.spawn(move || { pool.wait_closed(); println!("closed"); });
                }
                None if line == "release" => {
                    *release.given.lock().unwrap() = true;
                    release.changed.notify_all();
                }
                _ => return Err(io::ErrorKind::InvalidInput.into()),
            }
        }
        Ok(())
    })
}
