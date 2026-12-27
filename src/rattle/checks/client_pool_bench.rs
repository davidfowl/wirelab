// Many callers on our Rattle pool. See bench/clients/pool/README.md for the protocol with run.py.
use http11::{ClientPool, ClientPoolError, ClientPoolOptions, ClientRequest};
use std::io::{self, BufRead, Write};
use std::net::TcpStream;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Instant;

fn call(pool: &ClientPool, next: &AtomicUsize, count: usize) -> Result<Vec<u128>, ClientPoolError> {
    let mut took = Vec::new();
    while next.fetch_add(1, Ordering::Relaxed) < count {
        let start = Instant::now();
        let reply = pool.send(&ClientRequest::new("GET", "/small"))?;
        assert!(reply.status == 200 && reply.body.len() == 13, "bad reply");
        took.push(start.elapsed().as_nanos());
    }
    Ok(took)
}

fn run(pool: &ClientPool, callers: usize, count: usize) -> Vec<u128> {
    let next = AtomicUsize::new(0);
    let mut all = Vec::new();
    std::thread::scope(|scope| {
        let tasks: Vec<_> = (0..callers).map(|_| scope.spawn(|| call(pool, &next, count))).collect();
        for task in tasks { all.extend(task.join().unwrap().unwrap()); }
    });
    all
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let number = |i: usize| args[i].parse::<usize>().unwrap();
    let host = format!("127.0.0.1:{}", args[1]);
    let peer = host.clone();
    let options = ClientPoolOptions { max_connections: number(2), ..ClientPoolOptions::default() };
    let pool = ClientPool::new(&host, options, move || {
        let socket = TcpStream::connect(peer.as_str())?;
        socket.set_nodelay(true)?;
        Ok(socket)
    })?;
    let mut line = String::new();
    run(&pool, number(3), number(4));
    println!("ready");
    io::stdin().lock().read_line(&mut line)?;
    let took = run(&pool, number(3), number(5));
    println!("done");
    io::stdin().lock().read_line(&mut line)?;
    let mut output = io::BufWriter::new(io::stdout().lock());
    for each in took { writeln!(output, "{each}")?; }
    Ok(())
}
