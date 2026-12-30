// The host for tests/server/overload/live/check.py (#441). Two listeners share
// one reading. Only its age runs on the driver's clock. All socket deadlines
// use real time.
use http11::{AdmissionPressure, Endpoints, ExchangeOutcome, RequestBodyBudget, Response, Server, ServerHandoff,
             ServerMetrics, ServerOptions, ServerProtocol, ShutdownHandle, ShutdownResult};
use std::io;
use std::net::TcpListener;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::Arc;
use std::thread;
use std::time::Duration;

fn echo(channel: &mut dyn ServerHandoff) -> io::Result<()> {
    let mut data = [0];
    channel.read_exact(&mut data)?;
    channel.write_all(&data)?;
    channel.flush()
}

fn switch(method: &str) -> Response {
    if method == "CONNECT" { Response::accept_tunnel(echo) } else { Response::accept_upgrade(echo) }
}

fn refuses_bad_settings() {
    let age = Duration::from_secs(2);
    for (low, drain, refuse, samples, lifetime) in [
        (800, 800, 950, 3, age), (600, 950, 950, 3, age), (600, 800, 1001, 3, age),
        (600, 800, 950, 0, age), (600, 800, 950, 65536, age), (600, 800, 950, 3, Duration::ZERO),
    ] {
        assert!(AdmissionPressure::new(low, drain, refuse, samples, lifetime).is_err());
    }
    // The longest streak still fits, and the largest age never expires early.
    assert!(AdmissionPressure::new(600, 800, 950, 65535, Duration::MAX).is_ok());
}

pub fn run(kind: &str) -> io::Result<()> {
    refuses_bad_settings();
    let clock = Arc::new(AtomicU64::new(0));
    let time = clock.clone();
    let pressure = AdmissionPressure::with_clock(600, 800, 950, 3, Duration::from_secs(2),
        move || Duration::from_millis(time.load(Ordering::SeqCst)))?;
    let budget = RequestBodyBudget::new(8);
    let metrics = Arc::new(ServerMetrics::new());
    // Fewer workers than connections, so a pending upload leaves its worker.
    let options = || ServerOptions {
        admission_pressure: Some(pressure.clone()), workers: 2, max_connections: 8, max_body_bytes: 4,
        body_budget: Some(budget.clone()), continue_on_read: true, observer: Some(metrics.clone()),
        ..ServerOptions::default()
    };
    let switching = || ServerOptions {
        upgrade_protocol: Some("chat".to_owned()), tunnel_authority: Some("example.org:443".to_owned()), ..options()
    };
    let calls = Arc::new(AtomicUsize::new(0));
    let (buffered, streamed) = (calls.clone(), calls.clone());
    let table = Endpoints::new()
        .fixed_text("GET", "/", "ok", 0, None)?
        .buffered("POST", "/", &[], 4, None, move |mut request| {
            buffered.fetch_add(1, Ordering::SeqCst);
            Response::new(200, std::mem::take(&mut request.body))
        })?
        .streaming("POST", "/pull", &[], 4, None, move |_, body| {
            streamed.fetch_add(1, Ordering::SeqCst);
            Response::new(if body.drain().is_ok() { 200 } else { 400 }, Vec::new())
        })?
        .streaming("POST", "/pieces", &[], 4, None, |_, _| Response::receive(|piece|
            piece.trailers.is_some().then(|| Response::new(200, Vec::new()))))?;
    let http = TcpListener::bind("127.0.0.1:0")?;
    let handoff = TcpListener::bind("127.0.0.1:0")?;
    let (first, second) = (http.local_addr()?, handoff.local_addr()?);

    let mut stops: Vec<ShutdownHandle> = Vec::new();
    let mut ends = Vec::new();
    match kind {
        "graceful" => {
            let grace = Duration::from_secs(5);
            http.set_nonblocking(true)?;
            handoff.set_nonblocking(true)?;
            let one = http11::GracefulServer::from_listener(http, options(), grace)?;
            let two = http11::GracefulServer::from_listener(handoff, switching(), grace)?;
            stops.extend([one.shutdown_handle(), two.shutdown_handle()]);
            ends.push(thread::spawn(move || one.serve_endpoints(&table)));
            ends.push(thread::spawn(move || two.serve(|request| switch(&request.method))));
        }
        "ordinary" => {
            drop((http, handoff));
            let one = Server::bind(&first.to_string(), options())?;
            let two = Server::bind(&second.to_string(), switching())?;
            thread::spawn(move || one.serve_endpoints(&table).unwrap());
            thread::spawn(move || two.serve(|request| switch(&request.method)).unwrap());
        }
        // The host accepts each connection itself.
        "hosted" => {
            let (one, two) = (Arc::new((ServerProtocol::new(options())?, table)), Arc::new(ServerProtocol::new(switching())?));
            thread::spawn(move || for socket in http.incoming() {
                let one = one.clone();
                thread::spawn(move || one.0.serve_transport_endpoints(socket.unwrap(), &one.1));
            });
            thread::spawn(move || for socket in handoff.incoming() {
                let two = two.clone();
                thread::spawn(move || two.serve_transport(socket.unwrap(), |request| switch(&request.method)));
            });
        }
        _ => panic!("ordinary, graceful or hosted"),
    }
    println!("{} {}", first.port(), second.port());
    for line in io::stdin().lines() {
        let line = line?;
        let words: Vec<&str> = line.split(' ').collect();
        match words[..] {
            ["pair", cpu, memory] => pressure.publish(cpu.parse().unwrap(), memory.parse().unwrap()),
            ["advance", ms] => { clock.fetch_add(ms.parse::<u64>().unwrap(), Ordering::SeqCst); }
            ["missing"] => pressure.unavailable(),
            ["stats"] => {
                println!("{} {} {}", budget.available(), calls.load(Ordering::SeqCst),
                    metrics.count(ExchangeOutcome::Overloaded));
                continue;
            }
            _ => panic!("{line}"),
        }
        println!("{line}");
    }
    for stop in stops { stop.stop()?; }
    for end in ends { assert_eq!(end.join().unwrap()?, ShutdownResult::Drained); }
    Ok(())
}
