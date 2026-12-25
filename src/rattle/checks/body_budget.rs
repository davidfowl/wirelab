// Test-only adapter for tests/library/body_budget.py. Count decoded bytes
// held by running handlers independently of the library's reservation count.
use http11::{Request, RequestBodyBudget, Response, Server, ServerOptions, ServerProtocol, ShutdownResult};
use std::io::{self, Read};
use std::net::TcpListener;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Duration;

struct Probe {
    budget: RequestBodyBudget,
    held: AtomicUsize,
    most: AtomicUsize,
}

impl Probe {
    fn handle(&self, request: Request) -> Response {
        match request.path() {
            "/free" => Response::text(200, &self.budget.available().to_string()),
            "/most" => Response::text(200, &self.most.load(Ordering::SeqCst).to_string()),
            "/" => {
                let size = request.body.len();
                let now = self.held.fetch_add(size, Ordering::SeqCst) + size;
                self.most.fetch_max(now, Ordering::SeqCst);
                // Allow concurrent uploads to overlap, as in the Blood probe.
                thread::sleep(Duration::from_millis(1));
                self.held.fetch_sub(size, Ordering::SeqCst);
                Response::text(200, "ok")
            }
            _ => Response::new(404, Vec::new()),
        }
    }

    // A custom host supplies its own transports to one protocol instance.
    fn host(&self, listener: TcpListener, protocol: ServerProtocol) {
        for socket in listener.incoming() {
            protocol.serve_transport(socket.unwrap(), |request| self.handle(request));
        }
    }
}

fn options(body_budget: Option<RequestBodyBudget>) -> ServerOptions {
    ServerOptions {
        body_budget, max_body_bytes: 3, max_buffered_body_bytes: 4,
        ..ServerOptions::default()
    }
}

pub fn run(args: Vec<String>) -> io::Result<()> {
    assert_eq!(args.len(), 8);
    let capacity = args[0].parse::<usize>().unwrap();
    let address = |index: usize| format!("127.0.0.1:{}", args[index + 1]);
    let too_small = || options(Some(RequestBodyBudget::new(2)));
    assert!(ServerProtocol::new(too_small()).is_err());
    assert!(Server::bind(&address(0), too_small()).is_err());

    let probe = Probe {
        budget: RequestBodyBudget::new(capacity), held: AtomicUsize::new(0), most: AtomicUsize::new(0),
    };
    assert_eq!(probe.budget.capacity(), capacity);
    let shared = || options(Some(probe.budget.clone()));
    let first = Server::bind(&address(0), shared())?.graceful(Duration::from_millis(150))?;
    let control = first.shutdown_handle();
    let second = Server::bind(&address(1), shared())?;
    let third = TcpListener::bind(address(2))?;
    let fourth = TcpListener::bind(address(3))?;
    let third_protocol = ServerProtocol::new(shared())?;
    let fourth_protocol = ServerProtocol::new(shared())?;
    let private_a = Server::bind(&address(4), options(None))?;
    let private_b = Server::bind(&address(5), options(None))?;
    // Rattle selects streaming before parsing the request, so the pull
    // handler needs its own port on the same shared budget.
    let pull = Server::bind(&address(6), shared())?;

    thread::scope(|scope| {
        let handle = |request| probe.handle(request);
        let stopping = scope.spawn(move || first.serve(handle));
        scope.spawn(move || second.serve(handle).unwrap());
        scope.spawn(|| probe.host(third, third_protocol));
        scope.spawn(|| probe.host(fourth, fourth_protocol));
        scope.spawn(move || private_a.serve(handle).unwrap());
        scope.spawn(move || private_b.serve(handle).unwrap());
        scope.spawn(|| pull.serve_streaming(|request, body| {
            if request.path() != "/pull" { return probe.handle(request); }
            let mut data = Vec::new();
            body.read_to_end(&mut data).unwrap();
            assert_eq!(data, b"abc");
            assert!(body.is_complete());
            Response::text(200, &probe.budget.available().to_string())
        }).unwrap());

        let mut line = String::new();
        io::stdin().read_line(&mut line).unwrap();
        assert_eq!(line.trim(), "stop");
        control.stop().unwrap();
        assert_eq!(stopping.join().unwrap().unwrap(), ShutdownResult::TimedOut);
        println!("stopped");
        // The driver checks the surviving servers, then ends the process.
    });
    Ok(())
}
