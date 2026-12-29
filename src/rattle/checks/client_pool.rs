//! One pool driven by lines on standard input. tests/library/client_pool.py is the peer.
use http11::{ClientOptions, ClientPool, ClientPoolError, ClientPoolOptions, ClientRequest, ClientTrailers, ClientTransport, ClientUpload, TimedRead};
use std::io::{self, BufRead, Read, Write};
use std::net::TcpStream;
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

// Lets every close through once the test says so.
#[derive(Default)]
struct Release { given: Mutex<bool>, changed: Condvar }

/// Says that it is closing, and stays open until the test lets it.
struct Held<T> { inner: T, release: Arc<Release> }

impl<T> Drop for Held<T> {
    fn drop(&mut self) {
        let given = self.release.given.lock().unwrap();
        if !*given { println!("closing"); }
        // The socket itself closes when this returns.
        let _given = self.release.changed.wait_while(given, |given| !*given).unwrap();
    }
}

impl<T: Read> Read for Held<T> {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> { self.inner.read(dst) }
}

impl<T: TimedRead> TimedRead for Held<T> {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { self.inner.read_timeout(timeout) }
}

impl<T: Write> Write for Held<T> {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.inner.write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.inner.flush() }
}

impl<T: ClientTransport> ClientTransport for Held<T> {
    type Writer = T::Writer;
    fn configure(&self, timeout: Duration) -> io::Result<()> { self.inner.configure(timeout) }
    fn write_wait(&self, timeout: Duration) -> io::Result<()> { self.inner.write_wait(timeout) }
    fn try_upload(&mut self, bytes: &[u8]) -> io::Result<usize> { self.inner.try_upload(bytes) }
    fn upload_writer(&self) -> io::Result<T::Writer> { self.inner.upload_writer() }
    fn unread(&self) -> io::Result<bool> { self.inner.unread() }
    fn shutdown_write(&self) -> io::Result<()> { self.inner.shutdown_write() }
    fn abort_upload(writer: &T::Writer) { T::abort_upload(writer); }
}

/// Counting bytes: a source of as many as the path says after a dash, or a destination that
/// checks them. The bad ones fail after 1,000.
pub struct Content { pub at: usize, pub size: usize, bad: bool, changed: bool }

impl Content {
    pub fn new(path: &str) -> Self {
        let size = path.split_once('-').map_or(100_000, |(_, size)| size.parse().unwrap());
        Self { at: 0, size, bad: path.starts_with("/bad"), changed: false }
    }
    pub fn seen(&self) -> String { if self.changed { "changed".into() } else { self.at.to_string() } }
    fn check(&self) -> io::Result<()> {
        if self.bad && self.at >= 1000 { Err(io::Error::other("as the test asked")) } else { Ok(()) }
    }
}

impl Read for Content {
    fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
        self.check()?;
        let count = dst.len().min(self.size - self.at);
        for b in &mut dst[..count] { *b = (self.at % 251) as u8; self.at += 1; }
        Ok(count)
    }
}

impl Write for Content {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        for &b in bytes { self.changed |= b != (self.at % 251) as u8; self.at += 1; }
        self.check()?;
        Ok(bytes.len())
    }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

/// What a failed request says. The word failed stands for "may have been sent".
pub fn verdict(error: &ClientPoolError) -> String {
    let reason = match error {
        ClientPoolError::Full => "full".to_owned(),
        ClientPoolError::Closed => "refused".to_owned(),
        ClientPoolError::Refused => "invalid".to_owned(),
        ClientPoolError::Unopened(_) => "unopened".to_owned(),
        ClientPoolError::Failed { fault, .. } => format!("{fault:?}").to_lowercase(),
    };
    if error.may_have_been_sent() { format!("failed {reason}") } else { reason }
}

fn send<T: ClientTransport>(pool: &ClientPool<T>, method: &str, path: &str) {
    // The path can name the request, for tests/library/client_interrupt.py.
    let big = if path.starts_with("/big") { vec![0; 4 << 20] } else { Vec::new() };
    let mut request = ClientRequest::new(if big.is_empty() && !path.starts_with("/expect") { method } else { "POST" }, path);
    if matches!(request.method, "POST" | "PUT") { request.body = if big.is_empty() { b"ok" } else { &big }; }
    request.expect_continue = path.starts_with("/expect");
    let mut content = Content::new(path);
    let result = if path.starts_with("/down") || path.starts_with("/badsink") {
        pool.download(&request, &mut content).map(|reply| format!("{} {}", reply.status, content.seen()))
    } else if path.starts_with("/up") || path.starts_with("/badsource") {
        request.method = if path.starts_with("/upput") { "PUT" } else { "POST" };
        let size = content.size;
        let mut read = || Ok(vec![("X-Count".into(), size.to_string().into_bytes())]);
        let trailers = path.starts_with("/uptrail").then(|| ClientTrailers { names: &["X-Count"], read: &mut read });
        let upload = ClientUpload { source: &mut content, length: path.starts_with("/upfixed").then_some(size), trailers };
        pool.upload(&request, upload, &mut io::sink()).map(|reply| reply.status.to_string())
    } else {
        pool.send(&request).map(|reply| reply.status.to_string())
    };
    // One call per line, so that threads do not mix their lines.
    match result {
        Ok(said) => println!("{path} {said}"),
        Err(error) => println!("{path} {}", verdict(&error)),
    }
}

/// The most connections, the times in milliseconds and whether to send again.
pub fn options(args: &[String]) -> ClientPoolOptions {
    let number = |index: usize| args[index].parse::<u64>().unwrap();
    let limit = Duration::from_secs(2);
    ClientPoolOptions {
        max_connections: number(0) as usize,
        idle_timeout: Duration::from_millis(number(1)),
        max_wait: Duration::from_millis(number(2)),
        send_idempotent_again: args.get(3).is_some_and(|word| word == "again"),
        client: ClientOptions { read_timeout: limit, write_timeout: limit, ..ClientOptions::default() },
    }
}

pub fn run(port: &str, args: Vec<String>) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let peer = authority.clone();
    run_over(&authority, &args, move || TcpStream::connect(&peer))
}

/// The same over the caller's transport.
pub fn run_over<T: ClientTransport + Send>(authority: &str, args: &[String], open: impl Fn() -> io::Result<T> + Send + Sync + 'static) -> io::Result<()> {
    let options = options(args);
    let release = Arc::new(Release::default());
    if args.get(3).is_some_and(|stream| stream == "held") {
        let held = release.clone();
        let open = move || Ok(Held { inner: open()?, release: held.clone() });
        return serve(&ClientPool::new(authority, options, open)?, &release);
    }
    serve(&ClientPool::new(authority, options, open)?, &release)
}

fn serve<T: ClientTransport + Send>(pool: &ClientPool<T>, release: &Release) -> io::Result<()> {
    std::thread::scope(|scope| {
        for line in io::stdin().lock().lines() {
            let line = line?;
            match line.split_once(' ') {
                Some(("send", path)) => { let path = path.to_owned(); scope.spawn(move || send(pool, "GET", &path)); }
                Some(("post", path)) => { let path = path.to_owned(); scope.spawn(move || send(pool, if path.starts_with("/put") { "PUT" } else { "POST" }, &path)); }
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
