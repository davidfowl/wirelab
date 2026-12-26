//! One pool driven by lines on standard input. tests/library/client_pool.py is the peer.
use http11::{ClientOptions, ClientPool, ClientPoolError, ClientPoolOptions, ClientRequest};
use std::io::{self, BufRead};
use std::net::TcpStream;
use std::time::Duration;

fn send(pool: &ClientPool, method: &str, path: &str) {
    let mut request = ClientRequest::new(method, path);
    if method == "POST" { request.body = b"ok"; }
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
    let pool = &ClientPool::new(&authority, options, move || TcpStream::connect(&peer))?;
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
                _ => return Err(io::ErrorKind::InvalidInput.into()),
            }
        }
        Ok(())
    })
}
