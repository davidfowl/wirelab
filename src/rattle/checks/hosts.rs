//! One client for many hosts, driven by lines on standard input. tests/library/client_hosts.py
//! is every host. They all are one port here.
use http11::{ClientFault, ClientHosts, ClientPoolError, ClientPoolOptions, ClientRequest};
use std::io::{self, BufRead};
use std::net::TcpStream;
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

pub fn run(args: Vec<String>) -> io::Result<()> {
    let number = |i: usize| args[i].parse::<u64>().unwrap();
    let port = number(0) as u16;
    let options = ClientPoolOptions {
        max_connections: number(2) as usize, max_wait: Duration::from_millis(number(3)),
        idle_timeout: Duration::from_millis(number(4)), ..ClientPoolOptions::default()
    };
    let hosts = Arc::new(ClientHosts::new(number(1) as usize, options, move |host, at| {
        let (host, at) = (host.to_owned(), at);
        Ok(Box::new(move || {
            println!("open {host} {at}");
            if host == "closed.test" { return Err(io::ErrorKind::ConnectionRefused.into()); }
            if host == "slow.names" { std::thread::sleep(Duration::from_millis(1500)); }
            TcpStream::connect(("127.0.0.1", port))
        }))
    })?);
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
