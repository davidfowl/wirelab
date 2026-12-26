//! Loopback adapter for the shared progress schedules in wire.py (#175).
use http11::{Duplex, ExchangeOutcome, GracefulServer, Response, ServerMetrics, ServerOptions, ShutdownResult};
use std::io::{self, Read};
use std::net::TcpListener;
use std::sync::Arc;
use std::time::{Duration, Instant};

const SIZE: usize = 8 * 1024 * 1024;

#[derive(Clone, Copy)]
enum Order {
    ReadFirst,
    WriteFirst,
    Overlap,
}

fn transfer(exchange: &mut Duplex<'_>, order: Order) -> io::Result<()> {
    // One chunk larger than either socket window. The peer waits for
    // its first byte before uploading and for the upload before reading on.
    let bytes = vec![b'x'; SIZE];
    match order {
        Order::ReadFirst => {
            exchange.drain()?;
            exchange.write(&bytes)
        }
        Order::WriteFirst => {
            exchange.write(&bytes)?;
            exchange.drain()
        }
        Order::Overlap => exchange.parallel(
            |input| {
                let mut block = [0u8; 8192];
                while input.read(&mut block)? != 0 {}
                Ok(())
            },
            |write| write(&bytes),
        ),
    }
}

fn echo(exchange: &mut Duplex<'_>, order: Order) -> io::Result<()> {
    // wire.paused holds back the second byte across graceful shutdown.
    let mut first = [0u8; 1];
    let mut second = [0u8; 1];
    exchange.read_exact(&mut first)?;
    match order {
        Order::ReadFirst | Order::WriteFirst => {
            exchange.write(&first)?;
            exchange.read_exact(&mut second)?;
        }
        Order::Overlap => exchange.parallel(
            |input| input.read_exact(&mut second),
            |write| write(&first),
        )?,
    }
    exchange.write(&second)
}

#[derive(Clone, Copy)]
enum Fault { PendingRead, Read, Write }

fn swallow(exchange: &mut Duplex<'_>, fault: Fault) -> io::Result<()> {
    // For a writer failure, either hold the upload open or finish it
    // first. A complete upload isolates the callback failure latch.
    use std::sync::atomic::{AtomicBool, Ordering};
    let ready = AtomicBool::new(false);
    let result = exchange.parallel(
        |input| {
            let mut pair = [0u8; 2];
            if matches!(fault, Fault::PendingRead) {
                ready.store(true, Ordering::Release);
                return input.read_exact(&mut pair);
            }
            input.read_exact(&mut pair)?;
            assert_eq!(&pair, b"ab");
            if matches!(fault, Fault::Read) { return Err(io::ErrorKind::Other.into()); }
            ready.store(true, Ordering::Release);
            Ok(())
        },
        |write| {
            if matches!(fault, Fault::Read) { return write(b"x"); }
            let start = Instant::now();
            while !ready.load(Ordering::Acquire) {
                assert!(start.elapsed() < Duration::from_secs(3));
                std::thread::sleep(Duration::from_millis(1));
            }
            write(b"x")?;
            Err(io::ErrorKind::Other.into())
        },
    );
    assert!(result.is_err());
    assert_eq!(exchange.is_complete(), !matches!(fault, Fault::PendingRead));
    assert!(exchange.write(b"late").is_err());
    // A producer cannot hide a failed callback and publish a last chunk.
    Ok(())
}

fn observed(metrics: &ServerMetrics, expected: ExchangeOutcome) -> Response {
    // The peer withholds response reads until the exchange has retired.
    let start = Instant::now();
    while metrics.count(expected) == 0 {
        if start.elapsed() >= Duration::from_secs(3) {
            return Response::new(500, Vec::new());
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    Response::new(204, Vec::new())
}

fn main() -> io::Result<()> {
    let mode = std::env::args().nth(1).unwrap_or_default();
    let fault = match mode.as_str() {
        "writer-error" => Some(Fault::PendingRead),
        "swallow-read" => Some(Fault::Read),
        "swallow-write" => Some(Fault::Write),
        _ => None,
    };
    let order = match mode.as_str() {
        "read-first" => Order::ReadFirst,
        "write-first" => Order::WriteFirst,
        "" | "overlap" | "blocked" | "incomplete" => Order::Overlap,
        _ if fault.is_some() => Order::Overlap,
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    let metrics = Arc::new(ServerMetrics::new());
    let options = ServerOptions {
        workers: 2,
        max_body_bytes: SIZE,
        observer: Some(metrics.clone()),
        write_timeout: Duration::from_secs(if mode == "blocked" { 1 } else { 30 }),
        ..ServerOptions::default()
    };
    let listener = TcpListener::bind("127.0.0.1:0")?;
    let port = listener.local_addr()?.port();
    listener.set_nonblocking(true)?;
    let server = GracefulServer::from_listener(listener, options, Duration::from_millis(250))?;
    let control = server.shutdown_handle();
    println!("{port}");
    let result = server.serve_streaming(|request, _| {
        match request.path() {
            "/" => {
                let counts = metrics.clone();
                Response::duplex(200, move |exchange| {
                    echo(exchange, order)?;
                    // The independent echo must finish before the blocked writer times out.
                    if counts.count(ExchangeOutcome::ResponseTimeout) != 0 {
                        return Err(io::ErrorKind::TimedOut.into());
                    }
                    Ok(())
                })
            }
            "/overlap" if fault.is_some() => Response::duplex(200, move |exchange| swallow(exchange, fault.unwrap())),
            "/overlap" | "/blocked" => Response::duplex(200, move |exchange| transfer(exchange, order)),
            "/timeout" => observed(&metrics, ExchangeOutcome::ResponseTimeout),
            "/rejected" => observed(&metrics, ExchangeOutcome::Rejected),
            "/failed" => observed(&metrics, ExchangeOutcome::ApplicationFailed),
            "/stop" => {
                control.stop().unwrap();
                Response::new(204, Vec::new())
            }
            _ => Response::new(404, Vec::new()),
        }
    })?;
    for outcome in ExchangeOutcome::ALL {
        let count = metrics.count(outcome);
        if count != 0 && !matches!(outcome, ExchangeOutcome::Completed | ExchangeOutcome::Cancelled) {
            println!("{outcome:?} {count}");
        }
    }
    let status = match result {
        ShutdownResult::Drained => "drained",
        ShutdownResult::TimedOut => "expired",
    };
    println!("{status} {} {}", metrics.count(ExchangeOutcome::Completed), metrics.count(ExchangeOutcome::Cancelled));
    Ok(())
}
