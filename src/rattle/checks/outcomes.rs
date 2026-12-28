// Test-only adapter for tests/library/outcomes.py. Report the actual library
// events as they arrive, then its counter totals after all workers have joined.
use http11::{ExchangeObserver, ExchangeOutcome, Request, RequestBody, Response, Server,
    ListenerOutcome, ServerMetrics, ServerOptions, ShutdownHandle, ShutdownResult};
use std::io::{self, Read};
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::Duration;

struct Reports(ServerMetrics);

impl ExchangeObserver for Reports {
    fn ended(&self, outcome: ExchangeOutcome) {
        self.0.record(outcome);
        println!("{outcome:?}");
    }

    fn listener_ended(&self, outcome: ListenerOutcome) { self.0.record_listener(outcome); }
}

fn check_listener(metrics: &ServerMetrics, shutdown: Option<&ShutdownResult>, print: bool) {
    let drained = metrics.listener_count(ListenerOutcome::Drained);
    let expired = metrics.listener_count(ListenerOutcome::TimedOut);
    let failed = metrics.listener_count(ListenerOutcome::Failed);
    let expected = match shutdown {
        Some(ShutdownResult::Drained) => (1, 0, 0),
        Some(ShutdownResult::TimedOut) => (0, 1, 0),
        None => (0, 0, 1),
    };
    assert_eq!((drained, expired, failed), expected);
    if print { println!("listener {drained} {expired} {failed}"); }
}

struct Probe {
    control: ShutdownHandle,
    release: Mutex<Option<bool>>,
    changed: Condvar,
    late: Duration,
}

impl Probe {
    fn resume(&self, released: bool) {
        *self.release.lock().unwrap() = Some(released);
        self.changed.notify_all();
    }

    fn hold(&self) -> bool {
        println!("entered");
        let release = self.changed.wait_while(self.release.lock().unwrap(), |v| v.is_none()).unwrap();
        *release == Some(true)
    }

    fn pull(&self, request: Request, input: &mut RequestBody<'_>) -> Response {
        if request.path() == "/receive" {
            return Response::receive(|piece| piece.trailers.map(|_| Response::text(200, "ok")));
        }
        if matches!(request.path(), "/pull" | "/pull/zero") {
            println!("entered");
            if request.path() == "/pull/zero" {
                // Read accepts empty destinations. Zero here is not body EOF.
                assert_eq!(input.read(&mut []).unwrap(), 0);
                assert!(!input.is_complete());
            }
        }
        // A handler claiming success cannot erase a latched input failure.
        let _ = input.drain();
        self.handle(request)
    }

    fn handle(&self, request: Request) -> Response {
        let late = self.late;
        match request.path() {
            "/503" => Response::new(503, Vec::new()),
            "/invalid" => Response::new(99, Vec::new()),
            "/hold" => {
                if !self.hold() { assert!(self.control.wait_cancelled()); }
                Response::text(200, "ok")
            }
            // More than both socket buffers hold.
            "/large" => Response::new(200, vec![b'x'; 8 << 20]),
            "/stream/fail" => Response::stream(200, None, |body| {
                body.write(b"a")?;
                Err(io::ErrorKind::Other.into())
            }),
            "/stream/short" => Response::stream(200, Some(4), |body| body.write(b"a")),
            "/stream/over" => Response::stream(200, Some(4), |body| {
                let _ = body.write(b"abcde");
                Ok(())
            }),
            "/stream/pressure/1" | "/stream/pressure/2" => {
                let id = if request.path() == "/stream/pressure/1" { 1 } else { 2 };
                Response::stream(200, None, move |body| {
                    let block = vec![b'x'; 65536];
                    while body.write(&block).is_ok() {}
                    println!("failed {id}");
                    assert_eq!(body.write(b"").unwrap_err().kind(), io::ErrorKind::BrokenPipe);
                    assert_eq!(body.write(b"again").unwrap_err().kind(), io::ErrorKind::BrokenPipe);
                    println!("refused {id}");
                    // #392. Returning success cannot complete an interrupted chunked reply (RFC 9112 §8).
                    Ok(())
                })
            }
            "/stream/endless" | "/stream/ignore" => {
                let ignore = request.path() == "/stream/ignore";
                Response::stream(200, None, move |body| {
                    let block = vec![b'x'; 65536];
                    loop {
                        if let Err(error) = body.write(&block) {
                            return if ignore { Ok(()) } else { Err(error) };
                        }
                    }
                })
            }
            "/pieces/fail" | "/pieces/first" | "/pieces/empty" | "/pieces/endless" => {
                let last = match request.path() { "/pieces/fail" => 1, "/pieces/first" => 0, _ => usize::MAX };
                let empty = request.path() == "/pieces/empty";
                let mut made = 0;
                Response::pieces(200, None, move |piece| {
                    if made == last { return Err(io::ErrorKind::Other.into()); }
                    made += 1;
                    if empty && made > 1 { return Ok(true); }
                    piece.resize(65536, b'x');
                    Ok(true)
                })
            }
            "/pieces/large" => {
                let mut left = 128;
                Response::pieces(200, None, move |piece| {
                    left -= 1;
                    piece.resize(65536, b'x');
                    Ok(left > 0)
                })
            }
            "/stream/late" | "/stream/late-fail" => {
                let fail = request.path() == "/stream/late-fail";
                Response::stream(200, None, move |_| delayed(late, fail))
            }
            "/up/ok" => Response::accept_upgrade(|channel| channel.write_all(b"x")),
            "/up/stop" | "/up/stop-invalid" => {
                // Return the decision during grace, before forced cancellation.
                assert!(request.upgrade_protocol.is_some());
                assert!(!self.hold());
                assert!(self.control.is_stopping());
                let mut response = Response::accept_upgrade(|_| {
                    println!("unexpected handoff");
                    Ok(())
                });
                if request.path() == "/up/stop-invalid" { response.status = 200; }
                response
            }
            "/up/fail" => Response::accept_upgrade(|_| Err(io::ErrorKind::Other.into())),
            "/up/read" | "/up/ignore" => {
                let ignore = request.path() == "/up/ignore";
                Response::accept_upgrade(move |channel| {
                    let mut block = [0; 512];
                    loop {
                        match channel.read(&mut block) {
                            Ok(0) => return Ok(()),
                            Ok(_) => {}
                            Err(error) => return if ignore { Ok(()) } else { Err(error) },
                        }
                    }
                })
            }
            "/up/write" => Response::accept_upgrade(|channel| {
                let block = vec![b'x'; 65536];
                loop { channel.write_all(&block)?; }
            }),
            "/up/late" | "/up/late-fail" => {
                let fail = request.path() == "/up/late-fail";
                Response::accept_upgrade(move |_| delayed(late, fail))
            }
            _ => Response::text(200, "ok"),
        }
    }
}

fn delayed(late: Duration, fail: bool) -> io::Result<()> {
    thread::sleep(late);
    if fail { Err(io::ErrorKind::Other.into()) } else { Ok(()) }
}

fn command() -> String {
    let mut line = String::new();
    io::stdin().read_line(&mut line).unwrap();
    line.trim().to_owned()
}

// Rattle selects the handler kind once per listener. The overload schedule
// must hold a real buffered reservation, while pull schedules use the reader.
pub fn run(args: Vec<String>, buffered: bool) -> io::Result<()> {
    let listener = args.len() == 10 && args[9] == "listener";
    assert!(args.len() == 9 || listener);
    let millis = |index: usize| Duration::from_millis(args[index].parse().unwrap());
    let reports = Arc::new(Reports(ServerMetrics::new()));
    let observer: Arc<dyn ExchangeObserver> = reports.clone();
    // A single value exercises the listener default. A pair keeps upload
    // credit fixed while varying how much output may wait off worker.
    let (requests, pending) = match args[8].split_once(':') {
        Some((input, output)) => (input.parse().unwrap(), Some(output.parse().unwrap())),
        None => (args[8].parse().unwrap(), None),
    };
    let options = ServerOptions {
        observer: Some(observer),
        workers: args[1].parse().unwrap(),
        max_body_bytes: 4, max_buffered_body_bytes: requests,
        max_pending_response_bytes: pending,
        header_timeout: millis(4), body_timeout: millis(5),
        write_timeout: millis(6), handoff_timeout: millis(7),
        tunnel_authority: Some("a:1".to_owned()), upgrade_protocol: Some("fixture/1".to_owned()),
        ..ServerOptions::default()
    };
    let address = format!("127.0.0.1:{}", args[0].parse::<u16>().unwrap());
    let server = match Server::bind(&address, options) {
        Ok(server) => server.graceful(millis(2))?,
        Err(e) if e.kind() == io::ErrorKind::AddrInUse => {
            println!("unbound");
            check_listener(&reports.0, None, listener);
            return Ok(());
        }
        Err(e) => return Err(e),
    };
    let probe = Probe {
        control: server.shutdown_handle(), release: Mutex::new(None),
        changed: Condvar::new(), late: millis(3),
    };
    let outcome = thread::scope(|scope| {
        let listener = scope.spawn(|| {
            if buffered {
                server.serve(|request| probe.handle(request))
            } else {
                server.serve_streaming(|request, input| probe.pull(request, input))
            }
        });
        println!("ready");
        let mut action = command();
        if action == "release" {
            probe.resume(true);
            action = command();
        }
        probe.control.stop().unwrap();
        probe.resume(false);
        assert_eq!(action, "stop");
        listener.join().unwrap()
    })?;
    println!("stopped {outcome:?}");
    for name in ExchangeOutcome::ALL {
        println!("total {name:?} {}", reports.0.count(name));
    }
    check_listener(&reports.0, Some(&outcome), listener);
    Ok(())
}

// #4 and #10. Keep the same credit across listener replacements so a lost
// reservation cannot be hidden by allocating a fresh budget on restart.
pub fn mixed_stop(args: Vec<String>) -> io::Result<()> {
    assert_eq!(args.len(), 3);
    let address = format!("127.0.0.1:{}", args[0].parse::<u16>().unwrap());
    let grace = Duration::from_millis(args[1].parse().unwrap());
    let budget = http11::RequestBodyBudget::new(4);
    for generation in 0..args[2].parse::<usize>().unwrap() {
        if generation != 0 { assert_eq!(command(), "restart"); }
        let metrics = Arc::new(ServerMetrics::new());
        let observer: Arc<dyn ExchangeObserver> = metrics.clone();
        let server = Server::bind(&address, ServerOptions {
            workers: 2, max_body_bytes: 4, body_budget: Some(budget.clone()),
            max_pending_response_bytes: Some(2 * 65545),
            write_timeout: Duration::from_secs(20), body_timeout: Duration::from_secs(20),
            observer: Some(observer),
            ..ServerOptions::default()
        })?.graceful(grace)?;
        let probe = Probe {
            control: server.shutdown_handle(), release: Mutex::new(None),
            changed: Condvar::new(), late: Duration::from_secs(20),
        };
        let result = thread::scope(|scope| {
            let listener = scope.spawn(|| server.serve(|request| probe.handle(request)));
            println!("ready {}", budget.available());
            assert_eq!(command(), "credit");
            println!("credit {}", budget.available());
            assert_eq!(command(), "stop");
            probe.control.stop().unwrap();
            listener.join().unwrap()
        })?;
        check_listener(&metrics, Some(&result), false);
        let mut total = 0;
        for outcome in ExchangeOutcome::ALL { total += metrics.count(outcome); }
        println!("stopped {result:?} {} {} {} {} {}", budget.available(),
            metrics.count(ExchangeOutcome::Completed), metrics.count(ExchangeOutcome::Cancelled),
            metrics.count(ExchangeOutcome::Overloaded), total);
    }
    Ok(())
}
