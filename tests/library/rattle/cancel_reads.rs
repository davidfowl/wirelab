// Temporary native handler_checks entry point for #460. Pause a successful
// refill, stop the listener, then let the worker sample cancellation.
use http11::{GracefulServer, Request, RequestBody, Response, ServerOptions, ShutdownResult};
use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::{Condvar, Mutex};
use std::time::Duration;

#[derive(Default)]
struct Seen {
    prefix: usize,
    delivered: bool,
    trailers: usize,
    dispatch: bool,
    next: bool,
}

impl Seen {
    fn pull(&mut self, body: &mut RequestBody<'_>, trailer: bool, gate: &http11::Gate, ready: &(Mutex<bool>, Condvar)) {
        let mut prefix = [0xff; 4];
        let n = if trailer { 4 } else { 3 };
        body.read_exact(&mut prefix[..n]).unwrap();
        assert_eq!(&prefix[..n], &b"abcd"[..n]);
        self.prefix = n;
        assert!(!body.is_complete() && body.trailers().is_none());
        gate.arm(if trailer { 4 } else { 0 });
        *ready.0.lock().unwrap() = true;
        ready.1.notify_one();

        let mut dst = [0xff; 2];
        match body.read(&mut dst) {
            Ok(count) => {
                assert_eq!(count, if trailer { 0 } else { 1 });
                assert_eq!(dst, if trailer { [0xff; 2] } else { [b'd', 0xff] });
                assert!(body.is_complete());
                self.delivered = true;
                let fields = body.trailers().unwrap();
                self.trailers = fields.len();
                if trailer { assert_eq!(fields[0].1, b"yes".to_vec()); }
            }
            Err(_) => {
                assert_eq!(dst, [0xff; 2]);
                assert!(!body.is_complete() && body.trailers().is_none());
                assert!(body.read(&mut dst).is_err());
                assert_eq!(dst, [0xff; 2]);
                assert!(!body.is_complete() && body.trailers().is_none());
            }
        }
        assert_eq!(&prefix[..n], &b"abcd"[..n]);
    }
}

fn schedule(kind: &str, expired: bool) -> io::Result<()> {
    let listener = TcpListener::bind("127.0.0.1:0")?;
    let address = listener.local_addr()?;
    listener.set_nonblocking(true)?;
    let options = ServerOptions { workers: 1, max_requests: 2, ..ServerOptions::default() };
    let grace = if expired { Duration::from_millis(10) } else { Duration::from_secs(10) };
    let server = GracefulServer::from_listener(listener, options, grace)?;
    let control = server.shutdown_handle();
    let seen = Mutex::new(Seen::default());
    let ready = (Mutex::new(false), Condvar::new());
    let handle = |req: Request, body: Option<&mut RequestBody<'_>>| {
        let mut seen = seen.lock().unwrap();
        if req.path() == "/next" {
            seen.next = true;
            return Response::new(404, Vec::new());
        }
        assert_eq!(req.path(), "/body");
        assert!(!seen.dispatch && req.trailers.is_empty());
        seen.dispatch = true;
        if let Some(body) = body {
            assert!(req.body.is_empty());
            seen.pull(body, kind == "trailer", control.gate(), &ready);
        } else {
            assert_eq!(req.body, b"d".to_vec());
            seen.delivered = true;
        }
        // Even a handler that caught an error tries to send a success.
        Response::new(200, Vec::new())
    };

    std::thread::scope(|scope| -> io::Result<()> {
        let serving = scope.spawn(|| {
            if kind == "buffer" { server.serve(|req| handle(req, None)) }
            else { server.serve_streaming(|req, body| handle(req, Some(body))) }
        });
        let mut client = TcpStream::connect(address)?;
        client.set_read_timeout(Some(Duration::from_secs(10)))?;
        // The fourth LF after abcd completes the trailers, even across short reads.
        let (first, last) = match kind {
            "fixed" => ("Content-Length: 4\r\n\r\nabc", "d"),
            "trailer" => ("Transfer-Encoding: chunked\r\nTrailer: X-End\r\n\r\n4\r\nabcd",
                          "\r\n0\r\nX-End: yes\r\n\r\n"),
            "buffer" => ("Content-Length: 1\r\nExpect: 100-continue\r\n\r\n", "d"),
            _ => unreachable!(),
        };
        client.write_all(format!("POST /body HTTP/1.1\r\nHost: a\r\n{first}").as_bytes())?;
        if kind == "buffer" {
            let mut grant = [0; 25];
            client.read_exact(&mut grant)?;
            assert_eq!(&grant, b"HTTP/1.1 100 Continue\r\n\r\n");
            control.gate().arm(0);
        } else {
            drop(ready.1.wait_while(ready.0.lock().unwrap(), |armed| !*armed).unwrap());
        }
        client.write_all(format!("{last}GET /next HTTP/1.1\r\nHost: a\r\n\r\n").as_bytes())?;
        control.gate().wait_read();
        control.stop()?;
        if expired { assert!(control.wait_cancelled()); }
        assert_eq!(control.is_cancelled(), expired);
        control.gate().release_read();

        let mut wire = Vec::new();
        if let Err(error) = client.read_to_end(&mut wire) {
            if !expired || error.kind() != io::ErrorKind::ConnectionReset { return Err(error); }
        }
        let result = serving.join().unwrap()?;
        assert_eq!(result, if expired { ShutdownResult::TimedOut } else { ShutdownResult::Drained });
        if expired {
            assert!(wire.is_empty());
        } else {
            let date = wire.strip_prefix(b"HTTP/1.1 200 OK\r\nDate: ").unwrap();
            assert!(date[..29].iter().all(|&b| (32..=126).contains(&b)));
            assert_eq!(&date[25..], b" GMT\r\nConnection: close\r\nContent-Length: 0\r\n\r\n");
        }
        Ok(())
    })?;
    let seen = seen.into_inner().unwrap();
    assert!(!seen.next);
    println!("{kind},{},{},{},{},{},{}", expired as u8, seen.prefix, seen.delivered as u8,
             seen.trailers, seen.dispatch as u8, seen.next as u8);
    Ok(())
}

fn main() -> io::Result<()> {
    for kind in ["fixed", "trailer", "buffer"] {
        schedule(kind, false)?;
        schedule(kind, true)?;
    }
    Ok(())
}
