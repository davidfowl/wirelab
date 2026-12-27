// Many callers on hyper-util's pooled client. See ../README.md for the protocol with run.py.
use http_body_util::{BodyExt, Empty};
use hyper::{Uri, body::Bytes};
use hyper_util::{client::legacy::{Client, connect::HttpConnector}, rt::TokioExecutor};
use std::io::Write;
use std::sync::{Arc, atomic::{AtomicUsize, Ordering}};
use std::time::Instant;
use tokio::sync::Semaphore;

type Pool = Client<HttpConnector, Empty<Bytes>>;

async fn run(pool: &Pool, places: &Arc<Semaphore>, uri: &Uri, callers: usize, count: usize) -> Vec<u128> {
    let next = Arc::new(AtomicUsize::new(0));
    let tasks: Vec<_> = (0..callers).map(|_| {
        let (pool, places, uri, next) = (pool.clone(), places.clone(), uri.clone(), next.clone());
        tokio::spawn(async move {
            let mut took = Vec::new();
            while next.fetch_add(1, Ordering::Relaxed) < count {
                let start = Instant::now();
                // The client has no limit of its own.
                let place = places.acquire().await.unwrap();
                let reply = pool.get(uri.clone()).await.unwrap();
                assert_eq!(reply.status(), 200);
                assert_eq!(reply.into_body().collect().await.unwrap().to_bytes().len(), 13);
                drop(place);
                took.push(start.elapsed().as_nanos());
            }
            took
        })
    }).collect();
    let mut all = Vec::new();
    for task in tasks { all.extend(task.await.unwrap()); }
    all
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let number = |i: usize| args[i].parse::<usize>().unwrap();
    let uri: Uri = format!("http://127.0.0.1:{}/small", args[1]).parse().unwrap();
    let runtime = tokio::runtime::Builder::new_multi_thread().worker_threads(2).enable_all().build().unwrap();
    let mut connector = HttpConnector::new();
    connector.set_nodelay(true);
    let pool: Pool = Client::builder(TokioExecutor::new()).pool_max_idle_per_host(number(2)).build(connector);
    let places = Arc::new(Semaphore::new(number(2)));
    let mut line = String::new();
    let go = |count| runtime.block_on(run(&pool, &places, &uri, number(3), count));
    go(number(4));
    println!("ready");
    std::io::stdin().read_line(&mut line).unwrap();
    let took = go(number(5));
    println!("done");
    std::io::stdin().read_line(&mut line).unwrap();
    let mut output = std::io::BufWriter::new(std::io::stdout().lock());
    for each in took { writeln!(output, "{each}").unwrap(); }
}
