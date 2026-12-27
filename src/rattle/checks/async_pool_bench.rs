// Many callers on the pool that holds no thread for them. See bench/clients/pool/README.md.
mod tasks;
use http11::{AsyncClientPool, ClientPoolOptions, ClientRequest};
use std::io::{self, BufRead, Write};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tasks::Tasks;

async fn call(pool: Arc<AsyncClientPool>, path: Arc<str>, next: Arc<AtomicUsize>, count: usize, all: Arc<Mutex<Vec<u128>>>) {
    let mut took = Vec::new();
    while next.fetch_add(1, Ordering::Relaxed) < count {
        let start = Instant::now();
        // Start it first. A future that borrows across an await is hard to send.
        let exchange = pool.send(&ClientRequest::new("GET", &path));
        let reply = exchange.await.unwrap();
        assert!(reply.status == 200 && reply.body.len() == 13, "bad reply");
        took.push(start.elapsed().as_nanos());
    }
    all.lock().unwrap().append(&mut took);
}

fn run(pool: &Arc<AsyncClientPool>, path: &Arc<str>, callers: usize, count: usize) -> Vec<u128> {
    let (next, all, tasks) = (Arc::new(AtomicUsize::new(0)), Arc::new(Mutex::new(Vec::new())), Tasks::default());
    for _ in 0..callers { tasks.spawn(call(pool.clone(), path.clone(), next.clone(), count, all.clone())); }
    tasks.finish();
    tasks.run();
    let took = std::mem::take(&mut *all.lock().unwrap());
    took
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let number = |i: usize| args[i].parse::<usize>().unwrap();
    let host = format!("127.0.0.1:{}", args[1]);
    let path: Arc<str> = args.get(6).map_or("/small", |it| it.as_str()).into();
    let options = ClientPoolOptions { max_connections: number(2), max_wait: Duration::from_secs(60), ..ClientPoolOptions::default() };
    let pool = Arc::new(AsyncClientPool::new(&host, host.parse().unwrap(), Duration::from_secs(10), options)?);
    let mut line = String::new();
    run(&pool, &path, number(3), number(4));
    println!("ready");
    io::stdin().lock().read_line(&mut line)?;
    let took = run(&pool, &path, number(3), number(5));
    println!("done");
    io::stdin().lock().read_line(&mut line)?;
    let mut output = io::BufWriter::new(io::stdout().lock());
    for each in took { writeln!(output, "{each}")?; }
    Ok(())
}
