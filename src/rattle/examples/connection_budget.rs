// #452. Record the shared five-slot schedule in spec/vigil/connection_budget.vigil.
// The driver bounds the whole run. Each step waits for an event, never a delay.
use http11::{ConnectionBudget, GracefulServer, Response, Server, ServerOptions, ServerProtocol,
             ServerTransport, ShutdownResult, TimedRead};
use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::Duration;

#[derive(Default)]
struct Gate {
    stage: Mutex<u8>,
    changed: Condvar,
}

impl Gate {
    fn signal(&self, stage: u8) {
        *self.stage.lock().unwrap() = stage;
        self.changed.notify_all();
    }

    fn wait(&self, stage: u8) {
        let guard = self.stage.lock().unwrap();
        drop(self.changed.wait_while(guard, |at| *at < stage).unwrap());
    }

    fn hold(&self) {
        self.signal(1);
        self.wait(2);
    }
}

// The hosted peer waits at the first read, then reports EOF. The refused
// peer must see no I/O at all. Neither can refund its slot before teardown.
struct Peer {
    read: Option<Arc<Gate>>,
    budget: ConnectionBudget,
}

impl Read for Peer {
    fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
        self.read.as_ref().expect("read after refusal").hold();
        Ok(0)
    }
}

impl TimedRead for Peer {
    fn read_timeout(&self, _: Duration) -> io::Result<()> {
        assert!(self.read.is_some());
        Ok(())
    }
}

impl Write for Peer {
    fn write(&mut self, _: &[u8]) -> io::Result<usize> { panic!("unexpected write") }
    fn flush(&mut self) -> io::Result<()> { panic!("unexpected flush") }
}

impl ServerTransport for Peer {
    fn write_timeout(&self, _: Duration) -> io::Result<()> { panic!("unexpected write timeout") }
}

impl Drop for Peer {
    fn drop(&mut self) { assert_eq!(self.budget.free(), 0); }
}

fn listener() -> io::Result<TcpListener> {
    let socket = TcpListener::bind("127.0.0.1:0")?;
    socket.set_nonblocking(true)?;
    Ok(socket)
}

fn get(port: u16) -> io::Result<TcpStream> {
    let mut client = TcpStream::connect(("127.0.0.1", port))?;
    client.write_all(b"GET / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")?;
    Ok(client)
}

fn check(mut client: TcpStream) -> io::Result<()> {
    let mut bytes = Vec::new();
    client.read_to_end(&mut bytes)?;
    assert!(bytes.starts_with(b"HTTP/1.1 204 "));
    Ok(())
}

fn main() -> io::Result<()> {
    let grace = Duration::from_secs(10);
    let budget = ConnectionBudget::new(5);
    let options = || ServerOptions {
        workers: 1, max_connections: 2, connection_budget: Some(budget.clone()),
        ..ServerOptions::default()
    };
    assert_eq!(budget.free(), 5);
    println!("trace \"connection budget\"");
    println!("  from scenario 1 seed 0");
    println!("  observes first, second, hosted, refused, draining, cancelled, shortfall, stopped, finished, failed_bind");
    println!("  expect holds");
    let mut tick = 0;
    let mut mark = |name: &str, expected: usize| {
        tick += 1;
        let free = budget.free();
        println!("  {name}({free}) {tick}");
        if free != expected {
            eprintln!("{name} expected {expected} free slots, got {free}");
            std::process::exit(1);
        }
    };

    let a = listener()?;
    let port_a = a.local_addr()?.port();
    let first = GracefulServer::from_listener(a, options(), grace)?;
    let drain = first.shutdown_handle();
    let handler = Arc::new(Gate::default());
    let held = handler.clone();
    let serving_a = thread::spawn(move || first.serve(|_| {
        held.hold();
        Response::new(204, Vec::new())
    }));
    let response = get(port_a)?;
    handler.wait(1);
    mark("first", 3);

    let b = listener()?;
    let port_b = b.local_addr()?.port();
    let second = GracefulServer::from_listener(b, options(), grace)?;
    let stop = second.shutdown_handle();
    let serving_b = thread::spawn(move || second.serve(|_| Response::new(204, Vec::new())));
    check(get(port_b)?)?;
    mark("second", 1);

    let protocol = Arc::new(ServerProtocol::new(options())?);
    let host = protocol.clone();
    let reading = Arc::new(Gate::default());
    let peer = Peer { read: Some(reading.clone()), budget: budget.clone() };
    let hosted = thread::spawn(move || host.serve_transport(peer, |_| panic!("unexpected request")));
    reading.wait(1);
    mark("hosted", 0);
    let refused = Peer { read: None, budget: budget.clone() };
    assert!(protocol.serve_transport(refused, |_| panic!("unexpected request")).is_none());
    mark("refused", 0);

    drain.stop()?;
    assert!(drain.is_stopping());
    mark("draining", 0);
    reading.signal(2);
    assert!(hosted.join().unwrap().is_some());
    mark("cancelled", 1);

    let spare = listener()?;
    let port = spare.local_addr()?.port();
    let queued = TcpStream::connect(("127.0.0.1", port))?;
    let third = GracefulServer::from_listener(spare.try_clone()?, options(), grace);
    assert_eq!(third.err().unwrap().kind(), io::ErrorKind::WouldBlock);
    assert_eq!(spare.accept()?.1.port(), queued.local_addr()?.port());
    mark("shortfall", 1);

    stop.stop()?;
    assert_eq!(serving_b.join().unwrap()?, ShutdownResult::Drained);
    mark("stopped", 3);
    handler.signal(2);
    check(response)?;
    assert_eq!(serving_a.join().unwrap()?, ShutdownResult::Drained);
    mark("finished", 5);

    let failed = Server::bind(&format!("127.0.0.1:{port}"), options());
    assert_eq!(failed.err().unwrap().kind(), io::ErrorKind::AddrInUse);
    mark("failed_bind", 5);
    Ok(())
}
