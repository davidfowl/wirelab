//! Linux child process for evidence/check-listener-activation.py.
//! The supervisor keeps the listening socket open across generations.
use http11::{Endpoints, GracefulServer, Response, ServerOptions, ShutdownResult};
use std::io::{self, Read};
use std::net::TcpListener;
use std::os::fd::FromRawFd;
use std::sync::{Arc, Condvar, Mutex, atomic::{AtomicU64, Ordering}};
use std::time::Duration;

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let fd = args.next().and_then(|s| s.parse::<i32>().ok())
        .filter(|&n| n >= 3).ok_or(io::ErrorKind::InvalidInput)?;
    let label = match args.next().as_deref() {
        Some("handover") => 0,
        Some("A") => b'A',
        Some("B") => b'B',
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    let mut expire = false;
    let mut empty = false;
    let mut stream = false;
    if label != 0 {
        for flag in args.by_ref() {
            match flag.as_str() {
                "expire" if !expire && !empty => expire = true,
                "empty" if !empty && !expire => empty = true,
                "stream" if !stream => stream = true,
                _ => return Err(io::ErrorKind::InvalidInput.into()),
            }
        }
    }

    // SAFETY: The test supervisor passes one dedicated, open, nonblocking TCP
    // listener via pass_fds. This is the only owner of that descriptor in
    // this child. Never change the shared file flags or shut down the socket.
    let listener = unsafe { TcpListener::from_raw_fd(fd) };
    if label == 0 { return handover(listener, args.collect()); }
    let options = ServerOptions { workers: 1, max_connections: 1, ..ServerOptions::default() };
    let grace = if empty { Duration::from_nanos(1) }
        else if expire { Duration::from_millis(150) }
        else { Duration::from_secs(5) };
    let server = GracefulServer::from_listener(listener, options, grace)?;
    let control = server.shutdown_handle();

    std::thread::scope(|scope| {
        let serving = scope.spawn(|| {
            if stream {
                server.serve_streaming(|_, input| {
                    let mut reply = vec![label];
                    if input.read_to_end(&mut reply).is_err() {
                        return Response::new(400, Vec::new());
                    }
                    Response::new(200, reply)
                })
            } else {
                server.serve(|request| {
                    let mut reply = vec![label];
                    reply.extend_from_slice(&request.body);
                    Response::new(200, reply)
                })
            }
        });
        println!("ready");
        let mut command = String::new();
        let read = io::stdin().read_line(&mut command);
        control.stop()?;
        read?;
        if command.trim() != "stop" { return Err(io::ErrorKind::InvalidInput.into()); }
        println!("draining");
        match serving.join().unwrap()? {
            ShutdownResult::Drained => println!("drained"),
            ShutdownResult::TimedOut => println!("timedout"),
        }
        Ok(())
    })
}

// tests/server/shutdown/handover/rattle uses the same commands and
// per-generation reply format as the Blood supervisor.
fn command() -> io::Result<String> {
    let mut line = String::new();
    io::stdin().read_line(&mut line)?;
    Ok(line.trim().to_owned())
}

fn plan(label: u8, calls: Arc<AtomicU64>) -> io::Result<Endpoints> {
    let get = calls.clone();
    let buffered = calls.clone();
    Endpoints::new()
        .buffered("GET", "/3", &[], 0, None, move |_| {
            get.fetch_add(1, Ordering::Relaxed);
            Response::new(200, vec![label, b':', b'o', b'k'])
        })?
        .buffered("POST", "/2", &[], 3, None, move |request| {
            buffered.fetch_add(1, Ordering::Relaxed);
            let mut reply = vec![label, b':'];
            reply.extend_from_slice(&request.body);
            Response::new(200, reply)
        })?
        .streaming("POST", "/4", &[], 3, None, move |_, input| {
            calls.fetch_add(1, Ordering::Relaxed);
            let mut reply = vec![label, b':'];
            if input.read_to_end(&mut reply).is_err() { return Response::new(400, Vec::new()); }
            Response::new(200, reply)
        })
}

fn handover(listener: TcpListener, args: Vec<String>) -> io::Result<()> {
    let invalid = io::ErrorKind::InvalidInput;
    let hold = args.len() == 3 && args[2] == "hold";
    if (!hold && args.len() != 2) || (args[0] != "o" && args[0] != "n") { return Err(invalid.into()); }
    let interval = args[1].parse::<i64>().map_err(|_| invalid)?;
    println!("ready");
    let calls = Arc::new(AtomicU64::new(0));
    let (workers, endpoints) = match command()?.as_str() {
        "go plan" if !hold => (1, Some(plan(args[0].as_bytes()[0], calls.clone())?)),
        "go 1" => (1, None),
        "go" | "tight" => (2, None),
        _ => return Err(invalid.into()),
    };
    let options = ServerOptions { workers, max_connections: workers, ..ServerOptions::default() };
    let grace = Duration::from_secs(10);
    let server = if interval == -1 {
        GracefulServer::from_listener(listener, options, grace)?
    } else {
        let duration = Duration::from_millis(u64::try_from(interval).map_err(|_| invalid)?);
        match GracefulServer::with_preparation(listener, options, grace, duration) {
            Err(error) if interval == 0 && error.kind() == invalid => {
                println!("invalid");
                println!("{{\"handlers\":0}}");
                return Ok(());
            }
            other => other?,
        }
    };
    let control = server.shutdown_handle();
    let released = Mutex::new(false);
    let changed = Condvar::new();
    std::thread::scope(|scope| {
        // Announce permission before a fast handler can announce entry.
        println!("go");
        let serving = scope.spawn(|| {
            if let Some(table) = &endpoints { return server.serve_endpoints(table); }
            server.serve(|req| {
                calls.fetch_add(1, Ordering::Relaxed);
                if hold && req.target == "/1" {
                    println!("entered");
                    let gate = released.lock().unwrap();
                    drop(changed.wait_while(gate, |open| !*open).unwrap());
                }
                let path = req.target.trim_start_matches('/');
                let reply = format!("{}:{}:{}:{}", args[0], path, req.method, req.body.len());
                Response::new(200, reply.into_bytes())
            })
        });
        let mut waiting = hold;
        let mut supervise = || -> io::Result<()> {
            loop {
                match command()?.as_str() {
                    "held" if waiting => continue, // The handler itself acknowledges entry.
                    "prepare" => {
                        if control.prepare()? {
                            println!("prepared");
                            continue;
                        }
                        println!("unprepared");
                    }
                    "stop" => control.stop()?,
                    "expire" => {}
                    "resume" if waiting => {
                        *released.lock().unwrap() = true;
                        changed.notify_all();
                        waiting = false;
                        println!("released");
                        continue;
                    }
                    "release" if waiting && control.is_stopping() => {
                        println!("released");
                        break;
                    }
                    _ => return Err(invalid.into()),
                }
                if !control.wait_stopping() { return Err(invalid.into()); }
                println!("stopping");
                if !waiting { break; }
            }
            Ok(())
        };
        let result = supervise();
        *released.lock().unwrap() = true;
        changed.notify_all();
        if result.is_err() { control.stop()?; }
        result?;
        if serving.join().unwrap()? != ShutdownResult::Drained { return Err(invalid.into()); }
        println!("drained");
        println!("{{\"handlers\":{}}}", calls.load(Ordering::Relaxed));
        Ok(())
    })
}
