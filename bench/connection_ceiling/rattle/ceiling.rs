// One process per measurement. Keep the complete buffered Request alive
// until the driver has sampled memory and released the waiting exchanges.
use http11::{Request, Response, Server, ServerOptions};
use std::sync::{Arc, Condvar, Mutex};
use std::time::Duration;

struct State {
    entered: usize,
    released: bool,
}

struct Probe {
    state: Mutex<State>,
    changed: Condvar,
}

impl Probe {
    fn hold(&self) {
        let mut state = self.state.lock().unwrap();
        state.entered += 1;
        state = self.changed.wait_while(state, |s| !s.released).unwrap();
        state.entered -= 1;
    }
}

fn handle(probe: &Arc<Probe>, request: Request) -> Response {
    match request.path() {
        "/entered" => {
            let count = probe.state.lock().unwrap().entered;
            Response::text(200, &count.to_string())
        }
        "/release" => {
            probe.state.lock().unwrap().released = true;
            probe.changed.notify_all();
            Response::static_text(200, "ok")
        }
        "/hold" => {
            probe.hold();
            drop(request);
            Response::static_text(200, "released")
        }
        "/respond" => {
            let probe = probe.clone();
            let mut response = Response::stream(200, Some(2), move |body| {
                body.write(b"a")?;
                probe.hold();
                body.write(b"b")?;
                drop(request);
                Ok(())
            });
            for _ in 0..90 {
                response.headers.push(("X-Pad".to_string(), vec![b'r'; 700]));
            }
            response
        }
        _ => Response::new(404, Vec::new()),
    }
}

fn main() -> std::io::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    assert_eq!(args.len(), 4, "expected port max_connections workers max_body_bytes");
    let hour = Duration::from_secs(3600);
    let options = ServerOptions {
        max_connections: args[1].parse().unwrap(),
        workers: args[2].parse().unwrap(),
        max_body_bytes: args[3].parse().unwrap(),
        header_timeout: hour,
        body_timeout: hour,
        write_timeout: hour,
        ..ServerOptions::default()
    };
    let probe = Arc::new(Probe {
        state: Mutex::new(State { entered: 0, released: false }),
        changed: Condvar::new(),
    });
    let server = Server::bind(&format!("127.0.0.1:{}", args[0]), options)?;
    server.serve(|request| handle(&probe, request))
}
