// #451. One binary for both arms of bench/overload. Keep parsing and
// acknowledging the sampler's input even with fixed admission.
use http11::{AdmissionPressure, Endpoints, GracefulServer, RequestBodyBudget, Response,
             ServerOptions, ShutdownResult};
use std::io;
use std::net::TcpListener;
use std::thread;
use std::time::Duration;

fn main() -> io::Result<()> {
    let pressure = match std::env::args().nth(1).as_deref() {
        Some("fixed") => None,
        Some("adaptive") => Some(AdmissionPressure::new(600, 800, 950, 3, Duration::from_millis(600))?),
        _ => panic!("expected fixed or adaptive"),
    };
    let budget = RequestBodyBudget::new(8 * 1024 * 1024);
    let options = ServerOptions {
        workers: 8, max_connections: 8, max_requests: 1000, max_body_bytes: 1024 * 1024,
        body_budget: Some(budget.clone()), admission_pressure: pressure.clone(),
        ..ServerOptions::default()
    };
    let routes = Endpoints::new()
        .fixed_text("GET", "/", "ok", 0, None)?
        .buffered("POST", "/", &[], options.max_body_bytes, None, |mut request| {
            Response::new(200, std::mem::take(&mut request.body))
        })?;

    // Keep the standard listener's backlog of 128 for the eight-slot comparison.
    let socket = TcpListener::bind("127.0.0.1:18761")?;
    socket.set_nonblocking(true)?;
    let server = GracefulServer::from_listener(socket, options, Duration::from_secs(2))?;
    let stop = server.shutdown_handle();
    let serving = thread::spawn(move || server.serve_endpoints(&routes));
    println!("ready");
    for line in io::stdin().lines() {
        let line = line?;
        let words: Vec<&str> = line.split(' ').collect();
        match words[..] {
            ["pair", cpu, memory] => {
                let cpu = cpu.parse().unwrap();
                let memory = memory.parse().unwrap();
                if let Some(publisher) = &pressure { publisher.publish(cpu, memory); }
            }
            ["missing"] => {
                if let Some(publisher) = &pressure { publisher.unavailable(); }
            }
            _ => panic!("expected a pressure pair or missing"),
        }
        println!("{line}");
    }
    stop.stop()?;
    assert_eq!(serving.join().unwrap()?, ShutdownResult::Drained);
    assert_eq!(budget.available(), budget.capacity());
    Ok(())
}
