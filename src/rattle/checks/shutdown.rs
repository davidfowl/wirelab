// Test-only adapter for conformance/shutdown.py. The controller remains
// reachable while no TCP requests can enter the old generation.
use http11::{Request, Response, Server, ServerOptions, ShutdownHandle, ShutdownResult};
use std::io;
use std::sync::{Arc, Condvar, Mutex};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::time::Duration;

const BODY: usize = 16 * 1024 * 1024;
const PENDING: usize = 1;
const WRITTEN: usize = 2;
const INTERRUPTED: usize = 3;

struct Probe {
    control: ShutdownHandle,
    release: Mutex<Option<bool>>,
    changed: Condvar,
    successors: AtomicUsize,
    write: AtomicUsize,
}

impl Probe {
    fn pause(&self) -> io::Result<()> {
        let release = self.changed.wait_while(self.release.lock().unwrap(), |value| value.is_none()).unwrap();
        if *release == Some(true) { return Ok(()); }
        drop(release);
        assert!(self.control.wait_cancelled());
        Err(io::ErrorKind::TimedOut.into())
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
            "/write" => {
                let probe = shared.clone();
                Response::stream(200, Some(BODY), move |body| {
                    let bytes = vec![b'w'; BODY];
                    probe.write.store(PENDING, Ordering::Release);
                    println!("writing");
                    let result = body.write(&bytes);
                    probe.write.store(if result.is_ok() { WRITTEN } else { INTERRUPTED }, Ordering::Release);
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

pub fn run(port: &str, milliseconds: u64) -> io::Result<()> {
    let address = format!("127.0.0.1:{port}");
    let grace = Duration::from_millis(milliseconds);
    let bind = || Server::bind(&address, ServerOptions { workers: 3, ..ServerOptions::default() })?.graceful(grace);
    let server = bind()?;
    let probe = Arc::new(Probe {
        control: server.shutdown_handle(), release: Mutex::new(None), changed: Condvar::new(),
        successors: AtomicUsize::new(0), write: AtomicUsize::new(0),
    });
    std::thread::scope(|scope| {
        let listener = scope.spawn(|| server.serve(|request| Probe::handle(&probe, request)));
        println!("ready");
        assert_eq!(command(), "stop");
        let write = probe.write.load(Ordering::Acquire);
        assert!(write == 0 || write == PENDING);
        probe.control.stop().unwrap();
        probe.control.stop().unwrap();
        assert_eq!(probe.write.load(Ordering::Acquire), write);
        println!("draining");
        let action = command();
        assert!(action == "release" || action == "wait");
        *probe.release.lock().unwrap() = Some(action == "release");
        probe.changed.notify_all();
        let outcome = listener.join().unwrap().unwrap();
        if write == PENDING {
            let expected = if outcome == ShutdownResult::Drained { WRITTEN } else { INTERRUPTED };
            assert_eq!(probe.write.load(Ordering::Acquire), expected);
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
