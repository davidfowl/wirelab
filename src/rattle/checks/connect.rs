//! Opens connections by name with a scripted resolver, for tests/library/client_connect.py.
use crate::tasks::Tasks;
use http11::{public_address, AsyncClientPool, ClientConnect, ClientConnectOptions, ClientPoolError, ClientPoolOptions, ClientRequest};
use std::io;
use std::sync::{Arc, Mutex};
use std::time::Duration;

pub fn run(pooled: bool, args: Vec<String>) -> io::Result<()> {
    let [host, port, limit, delay, rule] = &args[..] else { return Err(io::ErrorKind::InvalidInput.into()); };
    let millis = |text: &String| Duration::from_millis(text.parse().unwrap());
    let answer = Arc::new(Mutex::new(String::new()));
    let script = answer.clone();
    let (public, only) = (rule == "public", rule == "only");
    let target = ClientConnect::new(host, port.parse().unwrap(), ClientConnectOptions {
        limit: millis(limit), attempt_delay: millis(delay),
        allow: Some(Box::new(move |address| {
            let inside = matches!(address, std::net::IpAddr::V4(it) if it.octets()[..3] == [127, 0, 0] && it.octets()[3] >> 1 == 1);
            let yes = if only { inside } else { !public || public_address(address) };
            println!("{} {address}", if yes { "try" } else { "deny" });
            yes
        })),
        resolve: if rule == "system" { None } else { Some(Box::new(move |name: &str| {
            println!("asked {name}");
            let answer = script.lock().unwrap().clone();
            if answer == "hang" { loop { std::thread::sleep(Duration::from_secs(60)); } }
            // A real lookup takes a while. By then the loop hears of the answer only if somebody tells it.
            std::thread::sleep(Duration::from_millis(50));
            if answer == "fail" { return Err(io::ErrorKind::NotFound.into()); }
            Ok(answer.split(',').filter(|it| !it.is_empty()).map(|it| it.parse().unwrap()).collect())
        })) },
    })?;
    let word = |error: &io::Error| match error.kind() {
        io::ErrorKind::TimedOut => "timeout",
        io::ErrorKind::PermissionDenied => "none allowed",
        _ => "failed",
    };
    let (target, pool) = if pooled { (None, Some(AsyncClientPool::connecting("origin.test", target, ClientPoolOptions::default())?)) } else { (Some(target), None) };
    let tasks = Tasks::default();
    let worker = { let tasks = tasks.clone(); std::thread::spawn(move || tasks.run()) };
    for line in io::stdin().lines() {
        let line = line?;
        match line.split_once(' ') {
            Some(("answer", next)) => *answer.lock().unwrap() = next.to_owned(),
            Some(("public", address)) => println!("{}", if public_address(address.parse().unwrap()) { "yes" } else { "no" }),
            begin if line == "open" || line.starts_with("begin ") => {
                if let Some(target) = &target {
                    match target.open() {
                        Ok(socket) => println!("connected {}", socket.peer_addr()?.ip()),
                        Err(error) => println!("{}", word(&error)),
                    }
                }
                let Some(pool) = &pool else { continue; };
                let (name, path) = begin.map_or((String::new(), "/"), |(_, path)| (format!("{path} "), path));
                let exchange = pool.send(&ClientRequest { close: true, ..ClientRequest::new("GET", path) });
                tasks.spawn(async move {
                    match exchange.await {
                        Ok(reply) => println!("{name}connected {}", String::from_utf8_lossy(&reply.body)),
                        Err(ClientPoolError::Unopened(error)) => println!("{name}{}", word(&error)),
                        Err(_) => println!("{name}failed"),
                    }
                });
            }
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
    }
    tasks.finish();
    worker.join().map_err(|_| io::ErrorKind::Other.into())
}
