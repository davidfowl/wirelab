// Test-only adapter for conformance/shutdown.py. The controller remains
// reachable while no TCP requests can enter the old generation.
use http11::{Request, Response, Server, ServerOptions, ShutdownHandle, ShutdownResult};
use std::io::{self, Read};
use std::sync::{Arc, Condvar, Mutex};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

const BODY: usize = 16 * 1024 * 1024;

struct Probe {
    control: ShutdownHandle,
    release: Mutex<Option<bool>>,
    changed: Condvar,
    successors: AtomicUsize,
    started: AtomicUsize,
    completed: AtomicUsize,
    interrupted: AtomicUsize,
}

impl Probe {
    fn pause(&self) -> io::Result<()> {
        let release = self.changed.wait_while(self.release.lock().unwrap(), |value| value.is_none()).unwrap();
        if *release == Some(true) { return Ok(()); }
        drop(release);
        assert!(self.control.wait_cancelled());
        Err(io::ErrorKind::TimedOut.into())
    }

    fn pull(shared: &Arc<Probe>, request: Request, body: &mut http11::RequestBody<'_>) -> Response {
        if request.path() != "/pull" { return Self::handle(shared, request); }
        let mut data = [0; 4];
        body.read_exact(&mut data[..1]).unwrap();
        assert_eq!(data[0], b'd');
        assert!(!body.is_complete());
        println!("reading");
        let fixed = body.content_length().is_some();
        let result = if fixed { body.read_exact(&mut data[1..]) } else { body.drain() };
        if result.is_err() {
            assert!(body.drain().is_err() && !body.is_complete() && body.trailers().is_none());
            println!("failed");
        } else {
            if fixed { assert_eq!(&data, b"done"); }
            let count = body.trailers().unwrap().len();
            println!("complete {}", count);
        }
        // Try a success even after cancellation. The server must suppress it.
        Response::text(200, "done")
    }

    fn handle(shared: &Arc<Probe>, request: Request) -> Response {
        match request.path() {
            "/probe" => Response::text(200, "ok"),
            "/echo" => Response::new(200, request.body),
            "/held" => {
                println!("entered");
                let _ = shared.pause();
                Response::text(200, "done")
            }
            "/stream" => {
                let probe = shared.clone();
                Response::stream(200, None, move |body| {
                    body.write(b"d")?;
                    probe.pause()?;
                    body.write(b"one")
                })
            }
            path @ ("/write" | "/write/1" | "/write/2" | "/write/3") => {
                let id = path.strip_prefix("/write/").map(|n| n.as_bytes()[0]);
                let probe = shared.clone();
                Response::stream(200, Some(BODY), move |body| {
                    let bytes = vec![id.unwrap_or(b'w'); BODY];
                    probe.started.fetch_add(1, Ordering::Release);
                    println!("writing");
                    let result = body.write(&bytes);
                    let outcome = if result.is_ok() {
                        "written"
                    } else {
                        probe.interrupted.fetch_add(1, Ordering::Release);
                        "interrupted"
                    };
                    probe.completed.fetch_add(1, Ordering::Release);
                    if let Some(id) = id { println!("{} {}", outcome, char::from(id)); }
                    result
                })
            }
            _ => {
                shared.successors.fetch_add(1, Ordering::Relaxed);
                Response::new(404, Vec::new())
            }
        }
    }
}

fn command() -> String {
    let mut text = String::new();
    io::stdin().read_line(&mut text).unwrap();
    text.trim().to_owned()
}

// Exercise startup on the calling thread. Keep the host alive on error
// so the observer can check worker retirement and bind the original port.
pub fn startup(mode: &str, port: &str) -> io::Result<()> {
    let address = format!("127.0.0.1:{port}");
    let result = {
        let server = Server::bind(&address, ServerOptions::default())?;
        if mode == "ordinary" {
            server.serve(|_| Response::text(200, "Hello World!"))
        } else {
            assert_eq!(mode, "graceful");
            let server = server.graceful(Duration::from_secs(5))?;
            let control = server.shutdown_handle();
            let outcome = server.serve(|_| {
                control.stop().unwrap();
                Response::text(200, "Hello World!")
            });
            assert!(control.is_stopping());
            assert!(!control.wait_cancelled());
            outcome.map(|_| ())
        }
    };
    if result.is_err() {
        println!("returned");
        assert_eq!(command(), "exit");
    }
    result
}

pub fn run(port: &str, milliseconds: u64, body_ms: Option<u64>) -> io::Result<()> {
    let address = format!("127.0.0.1:{port}");
    let grace = Duration::from_millis(milliseconds);
    let bind = || {
        let mut options = ServerOptions { workers: 3, ..ServerOptions::default() };
        if let Some(ms) = body_ms { options.body_timeout = Duration::from_millis(ms); }
        Server::bind(&address, options)?.graceful(grace)
    };
    let server = bind()?;
    let probe = Arc::new(Probe {
        control: server.shutdown_handle(), release: Mutex::new(None), changed: Condvar::new(),
        successors: AtomicUsize::new(0), started: AtomicUsize::new(0),
        completed: AtomicUsize::new(0), interrupted: AtomicUsize::new(0),
    });
    std::thread::scope(|scope| {
        let listener = scope.spawn(|| {
            if body_ms.is_some() {
                server.serve_streaming(|request, body| Probe::pull(&probe, request, body))
            } else {
                server.serve(|request| Probe::handle(&probe, request))
            }
        });
        println!("ready");
        assert_eq!(command(), "stop");
        let pending = probe.started.load(Ordering::Acquire);
        assert_eq!(probe.completed.load(Ordering::Acquire), 0);
        probe.control.stop().unwrap();
        probe.control.stop().unwrap();
        assert_eq!(probe.completed.load(Ordering::Acquire), 0);
        println!("draining");
        let action = command();
        assert!(action == "release" || action == "wait");
        *probe.release.lock().unwrap() = Some(action == "release");
        probe.changed.notify_all();
        let outcome = listener.join().unwrap().unwrap();
        assert_eq!(probe.started.load(Ordering::Acquire), pending);
        assert_eq!(probe.completed.load(Ordering::Acquire), pending);
        if pending > 0 {
            assert_eq!(probe.interrupted.load(Ordering::Acquire) > 0, outcome == ShutdownResult::TimedOut);
        }
        println!("stopped {:?} {}", outcome, probe.successors.load(Ordering::Relaxed));
    });
    assert_eq!(command(), "restart");
    let again = bind()?;
    let control = again.shutdown_handle();
    std::thread::scope(|scope| {
        let listener = scope.spawn(|| again.serve(|_| Response::text(200, "new")));
        println!("ready");
        assert_eq!(command(), "stop");
        control.stop().unwrap();
        let outcome = listener.join().unwrap().unwrap();
        println!("stopped {:?} {}", outcome, probe.successors.load(Ordering::Relaxed));
    });
    Ok(())
}
