//! One client for many hosts, driven by lines on standard input. tests/library/client_hosts.py
//! is every host. They all are one port here.
use crate::tasks::Tasks;
use http11::{AsyncClientHosts, ClientConnect, ClientConnectOptions, ClientExchange, ClientFault, ClientHosts, ClientPoolError, ClientPoolOptions, ClientRequest, ClientTransport};
use std::io::{self, BufRead};
use std::net::{IpAddr, Ipv4Addr, TcpStream};
use std::sync::Arc;
use std::time::Duration;

fn word(error: ClientPoolError) -> &'static str {
    match error {
        ClientPoolError::Refused => "refused",
        ClientPoolError::Full => "full",
        ClientPoolError::Closed => "closed",
        ClientPoolError::Unopened(_) => "unopened",
        ClientPoolError::Failed { fault: ClientFault::TimedOut, .. } => "timedout sent",
        ClientPoolError::Failed { .. } => "failed sent",
    }
}

// The port here, the most connections and the options.
pub fn read(args: &[String]) -> (u16, usize, ClientPoolOptions) {
    let number = |i: usize| args[i].parse::<u64>().unwrap();
    (number(0) as u16, number(1) as usize, ClientPoolOptions {
        max_connections: number(2) as usize, max_wait: Duration::from_millis(number(3)),
        idle_timeout: Duration::from_millis(number(4)), ..ClientPoolOptions::default()
    })
}

async fn report(name: String, exchange: ClientExchange) {
    match exchange.await {
        Ok(reply) => println!("{name} {}", String::from_utf8_lossy(&reply.body)),
        Err(error) => println!("{name} {}", word(error)),
    }
}

/// The same without a thread for each request. One thread polls them all.
pub fn run_async(args: Vec<String>) -> io::Result<()> {
    let (port, most, options) = read(&args);
    let limit = args.get(5).map_or(10_000, |word| word.parse().unwrap());
    drive_async(AsyncClientHosts::new(most, options, stand_in(port, limit))?)
}

/// Every name leads to this port here.
pub fn stand_in(port: u16, limit: u64) -> impl Fn(&str, u16) -> io::Result<ClientConnect> + Send + Sync + 'static {
    move |host, at| {
        let host = host.to_owned();
        // The resolver stands in for every name, also for one that is an address.
        ClientConnect::new("any.test", port, ClientConnectOptions {
            limit: Duration::from_millis(limit),
            resolve: Some(Box::new(move |_| {
                println!("open {host} {at}");
                if host == "closed.test" { return Err(io::ErrorKind::ConnectionRefused.into()); }
                if host == "slow.names" { std::thread::sleep(Duration::from_millis(1500)); }
                if host.starts_with("hang") { std::thread::sleep(Duration::from_secs(4)); }
                Ok(vec![IpAddr::V4(Ipv4Addr::LOCALHOST)])
            })),
            ..ClientConnectOptions::default()
        })
    }
}

pub fn drive_async(hosts: AsyncClientHosts) -> io::Result<()> {
    let hosts = Arc::new(hosts);
    let tasks = Tasks::default();
    let worker = { let tasks = tasks.clone(); std::thread::spawn(move || tasks.run()) };
    let mut closers = Vec::new();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let words: Vec<&str> = line.split('\t').collect();
        match words[0] {
            "send" => {
                let exchange = hosts.send(words[2], &ClientRequest::new("GET", &format!("/{}", words[1])));
                tasks.spawn(report(words[1].to_owned(), exchange));
            }
            "pools" => println!("pools {}", hosts.count()),
            "close" => {
                hosts.close();
                let hosts = hosts.clone();
                closers.push(std::thread::spawn(move || { hosts.wait_closed(); println!("closed"); }));
            }
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
    }
    tasks.finish();
    worker.join().unwrap();
    for closer in closers { closer.join().unwrap(); }
    hosts.close();
    hosts.wait_closed();
    Ok(())
}

pub fn run(args: Vec<String>) -> io::Result<()> {
    let (port, most, options) = read(&args);
    let hosts = Arc::new(ClientHosts::new(most, options, move |host, at| {
        let (host, at) = (host.to_owned(), at);
        Ok(Box::new(move || {
            println!("open {host} {at}");
            if host == "closed.test" { return Err(io::ErrorKind::ConnectionRefused.into()); }
            if host == "slow.names" { std::thread::sleep(Duration::from_millis(1500)); }
            TcpStream::connect(("127.0.0.1", port))
        }))
    })?);
    drive(hosts)
}

pub fn drive<T: ClientTransport + Send + 'static>(hosts: Arc<ClientHosts<T>>) -> io::Result<()> {
    let mut running = Vec::new();
    for line in io::stdin().lock().lines() {
        let line = line?;
        let words: Vec<String> = line.split('\t').map(str::to_owned).collect();
        let hosts = hosts.clone();
        match words[0].as_str() {
            "send" => running.push(std::thread::spawn(move || {
                let target = format!("/{}", words[1]);
                match hosts.send(&words[2], &ClientRequest::new("GET", &target)) {
                    Ok(reply) => println!("{} {}", words[1], String::from_utf8_lossy(&reply.body)),
                    Err(error) => println!("{} {}", words[1], word(error)),
                }
            })),
            "pools" => println!("pools {}", hosts.count()),
            "close" => {
                hosts.close();
                running.push(std::thread::spawn(move || { hosts.wait_closed(); println!("closed"); }));
            }
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
    }
    for it in running { it.join().unwrap(); }
    hosts.close();
    hosts.wait_closed();
    Ok(())
}
