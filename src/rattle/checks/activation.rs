//! Linux child process for evidence/check-listener-activation.py.
//! The supervisor keeps the listening socket open across generations.
use http11::{GracefulServer, Response, ServerOptions, ShutdownResult};
use std::io::{self, Read};
use std::net::TcpListener;
use std::os::fd::FromRawFd;
use std::time::Duration;

fn main() -> io::Result<()> {
    let mut args = std::env::args().skip(1);
    let fd = args.next().and_then(|s| s.parse::<i32>().ok())
        .filter(|&n| n >= 3).ok_or(io::ErrorKind::InvalidInput)?;
    let label = match args.next().as_deref() {
        Some("A") => b'A',
        Some("B") => b'B',
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    let mut expire = false;
    let mut empty = false;
    let mut stream = false;
    for flag in args {
        match flag.as_str() {
            "expire" if !expire && !empty => expire = true,
            "empty" if !empty && !expire => empty = true,
            "stream" if !stream => stream = true,
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        }
    }

    // SAFETY: The test supervisor passes one dedicated, open, nonblocking TCP
    // listener via pass_fds. This is the only owner of that descriptor in
    // this child. Never change the shared file flags or shut down the socket.
    let listener = unsafe { TcpListener::from_raw_fd(fd) };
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
