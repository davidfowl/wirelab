use http11::{ClientConnection, ClientOptions, ClientRequest, ClientUpload};
use super::window::Trace;
use std::io::{self, BufRead, Write};
use std::net::TcpStream;
use std::time::Duration;

pub fn forward(port: &str, method: &str, host: &str, path: &str, mode: &str) -> io::Result<()> {
    let peer = format!("127.0.0.1:{port}");
    let mut client = ClientConnection::new(TcpStream::connect(&peer)?, "proxy.test:8080", ClientOptions::default())?;
    let mut first = ClientRequest::new("HEAD", "/first");
    first.forward_authority = Some("first.test");
    let mut request = ClientRequest::new(method, path);
    request.forward_authority = Some(host);
    if mode == "header" { request.headers.push(("hOsT".into(), b"other.test".to_vec())); }
    let mut count = 0;
    let result = client.pipeline(&[first, request, ClientRequest::new("OPTIONS", "*")], |res| {
        assert_eq!(res.status, 204);
        count += 1;
        Ok(())
    });
    if let Err(e) = result {
        if e.kind() != io::ErrorKind::InvalidInput { return Err(e); }
        assert_eq!(count, 0);
    } else { assert_eq!(count, 3); }
    assert!(client.can_send());
    let mut post = ClientRequest::new("POST", "/last");
    post.forward_authority = Some("last.test");
    post.body = b"ok";
    assert_eq!(client.send(&post)?.status, 204);
    assert_eq!(client.send(&ClientRequest::new("GET", "/next"))?.status, 204);
    assert!(!client.can_send());
    println!("{count}");
    Ok(())
}

// One reply, then a second use of the connection once the test says so.
pub fn reuse(port: &str, kind: &str) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let mut client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, ClientOptions::default())?;
    println!("{}", client.send(&ClientRequest::new("GET", "/1"))?.status);
    io::stdin().lock().read_line(&mut String::new())?;
    let next = ClientRequest::new("GET", "/2");
    let mut status = 0;
    let sent = match kind {
        "pipeline" => client.pipeline(&[next], |reply| { status = reply.status; Ok(()) }),
        "upgrade" => client.upgrade("/2", "chat").map(|owner| status = owner.status),
        _ => client.send(&next).map(|reply| status = reply.status),
    };
    match sent {
        Ok(()) => println!("{status}"),
        Err(_) => println!("refused {}", client.can_send() as u8),
    }
    Ok(())
}

// One exchange, then keep the client alive and never drop it. Only the library can close.
pub fn hold(port: &str, kind: &str, limit: &str) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let options = ClientOptions { read_timeout: Duration::from_millis(limit.parse().unwrap()), ..ClientOptions::default() };
    let mut client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, options)?;
    let request = ClientRequest::new("GET", "/1");
    let _ = if kind == "pipeline" { client.pipeline(&[request], |_| Ok(())) } else { client.send(&request).map(|_| ()) };
    println!("{}", if client.can_send() { "ready" } else { "closed" });
    if kind == "again" {
        io::stdin().lock().read_line(&mut String::new())?;
        match client.send(&ClientRequest::new("GET", "/2")) {
            Ok(reply) => println!("{}", reply.status),
            Err(_) => println!("refused"),
        }
    }
    std::thread::sleep(Duration::from_secs(30));
    drop(client);
    Ok(())
}

// Fields that would break the head are refused before a byte is sent. A sound one then goes out.
pub fn fields(port: &str) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let mut client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, ClientOptions::default())?;
    let with = |name: &str, value: &[u8]| {
        let mut request = ClientRequest::new("GET", "/1");
        request.headers.push((name.to_owned(), value.to_vec()));
        request
    };
    for value in ["a\r\nb", "a\rb", "a\nb", "a\r\n b", "a\0b"] {
        assert!(client.send(&with("X-A", value.as_bytes())).is_err() && client.can_send());
    }
    for name in ["X A", "X-A\r\n", "", "Transfer-Encoding", "Content-Length", "TE", "Connection", "Host", "Expect", "Upgrade", "Trailer", "Keep-Alive", "Proxy-Connection"] {
        assert!(client.send(&with(name, b"1")).is_err() && client.can_send());
    }
    let mut head = ClientRequest::new("HEAD", "/1");
    head.body = b"ok";
    assert!(client.send(&head).is_err() && client.can_send());
    assert!(client.send(&ClientRequest::new("GET", &authority)).is_err() && client.can_send());
    println!("{}", client.send(&with("X-A", b"one\ttwo"))?.status);
    println!("{}", client.send(&ClientRequest::new("POST", "/2"))?.status);
    Ok(())
}

// One use of the connection that says close, then an attempt at another send.
pub fn close(port: &str, kind: &str) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let mut client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, ClientOptions::default())?;
    let mut first = ClientRequest::new("GET", "/1");
    let mut second = ClientRequest::new("GET", "/2");
    let mut seen = String::new();
    let sent = match kind {
        "pipeline" | "middle" => {
            if kind == "middle" { first.close = true; } else { second.close = true; }
            client.pipeline(&[first, second], |reply| { seen += &format!("{} ", reply.status); Ok(()) })
        }
        "upload" => {
            first.method = "POST";
            first.close = true;
            let mut source: &[u8] = b"a";
            client.upload(&first, ClientUpload { source: &mut source, length: None, trailers: None }, &mut Vec::new())
                .map(|reply| seen = format!("{} ", reply.status))
        }
        _ => {
            first.close = true;
            if kind == "expect" {
                first.method = "POST";
                first.body = b"a";
                first.expect_continue = true;
            } else { first.headers.push(("X-Test".into(), b"one".to_vec())); }
            client.send(&first).map(|reply| seen = format!("{} ", reply.status))
        }
    };
    if sent.is_err() { seen = "invalid ".into(); }
    println!("{seen}{}", client.can_send() as u8);
    io::stdin().lock().read_line(&mut String::new())?;
    match client.send(&ClientRequest::new("GET", "/3")) {
        Ok(reply) => println!("{}", reply.status),
        Err(_) => println!("refused"),
    }
    Ok(())
}

pub fn observe(port: &str, mode: &str) -> io::Result<()> {
    let authority = format!("127.0.0.1:{port}");
    let options = ClientOptions { max_interim: 1, max_pipeline_requests: 3, ..ClientOptions::default() };
    let mut client = ClientConnection::new(TcpStream::connect(&authority)?, &authority, options)?;
    let requests = [
        ClientRequest::new("HEAD", "/1"),
        ClientRequest::new("GET", "/2"),
        ClientRequest::new("OPTIONS", "*"),
    ];
    // The first valid head must not escape before a later local rejection.
    for bad in ["POST", "CONNECT"] {
        let invalid = [ClientRequest::new("HEAD", "/1"), ClientRequest::new(bad, "/2")];
        assert!(client.pipeline(&invalid, |_| panic!()).is_err());
        assert!(client.can_send());
    }
    let ok = client.pipeline(&requests, |res| {
        let sum: usize = res.body.iter().map(|b| *b as usize).sum();
        println!("{} {} {} {}", res.status, res.body.len(), sum, res.trailers.len());
        if mode == "stop" { return Err(io::ErrorKind::Interrupted.into()); }
        Ok(())
    }).is_ok();
    let ready = client.can_send();
    println!("end {} {}", ok as u8, ready as u8);
    if ready {
        let reply = client.send(&ClientRequest::new("GET", "/next"))?;
        assert_eq!(reply.status, 204);
        assert!(!client.can_send());
    }
    Ok(())
}

fn send(trace: &Trace, reply: &str, timeout: Duration) -> io::Result<(bool, bool, usize)> {
    let options = ClientOptions { write_timeout: timeout, ..ClientOptions::default() };
    let mut client = ClientConnection::new(trace.peer(1024, reply, false)?, "test", options)?;
    let batch = [ClientRequest::new("HEAD", "/1"), ClientRequest::new("GET", "/2")];
    let mut count = 0;
    let result = client.pipeline(&batch, |_| { count += 1; Ok(()) });
    let ready = client.can_send();
    if ready {
        assert_eq!(trace.write_wait.get(), timeout);
    } else {
        assert!(trace.dropped.get());
        assert!(client.send(&ClientRequest::new("GET", "/next")).is_err());
    }
    if matches!(trace.write_fault.get(), Some("late" | "late-flush")) {
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::TimedOut);
        return Ok((false, ready, count));
    }
    Ok((result.is_ok(), ready, count))
}

fn write_controls() -> io::Result<()> {
    // A blocking transport can report success after the requested timeout.
    let limit = Duration::from_millis(10);
    for mode in ["late", "late-flush", "zero", "flush"] {
        let mut trace = Trace::default();
        trace.write_width = Some(3);
        trace.write_fault.set(Some(mode));
        trace.delayed = limit * 2;
        let wait = if mode.starts_with("late") { limit } else { ClientOptions::default().write_timeout };
        assert_eq!(send(&trace, "-", wait)?, (false, false, 0));
        assert!(!trace.ended.get());
        if mode == "late" { assert_eq!(trace.sent.borrow().len(), 3); }
        if mode == "zero" { assert!(trace.sent.borrow().is_empty()); }
        assert_eq!(trace.flushes.get(), mode.ends_with("flush") as usize);
    }
    Ok(())
}

pub fn writes() -> io::Result<()> {
    write_controls()?;
    let mut out = io::stdout();
    for line in io::stdin().lock().lines() {
        let row = line?;
        let fields: Vec<_> = row.split_ascii_whitespace().collect();
        let mut trace = Trace::default();
        trace.write_width = Some(fields[0].parse().unwrap());
        if fields[1] != "-" { trace.write_cut = Some(fields[1].parse().unwrap()); }
        // Interrupted writes may retry the same offset without a fresh budget.
        trace.write_fault.set(Some("interrupt"));
        let (ok, ready, count) = send(&trace, fields[2], ClientOptions::default().write_timeout)?;
        assert!(trace.dropped.get());
        write!(out, "{} {} {count} {} ", ok as u8, ready as u8, trace.fetched.get())?;
        if trace.sent.borrow().is_empty() { write!(out, "-")?; }
        for byte in trace.sent.borrow().iter() { write!(out, "{byte:02x}")?; }
        writeln!(out)?;
    }
    Ok(())
}

// The observer passes a connected loopback socket on stdin so it can
// bound both TCP windows before the handshake and sample the send queue.
pub fn pressure(port: &str, millis: &str) -> io::Result<()> {
    use std::os::fd::AsFd;
    use std::time::Instant;
    let stream = TcpStream::from(io::stdin().as_fd().try_clone_to_owned()?);
    let peer = stream.peer_addr()?;
    let authority = format!("127.0.0.1:{port}");
    if peer.to_string() != authority { return Err(io::ErrorKind::InvalidInput.into()); }
    let options = ClientOptions {
        write_timeout: Duration::from_millis(millis.parse().unwrap()),
        ..ClientOptions::default()
    };
    let mut client = ClientConnection::new(stream, &authority, options)?;
    let paths: Vec<_> = (0..8).map(|i| format!("/{i}")).collect();
    let mut batch = vec![ClientRequest::new("HEAD", "/first")];
    for path in &paths {
        let mut request = ClientRequest::new("GET", path);
        request.headers.push(("X-Pad".to_owned(), vec![b'x'; 7500]));
        batch.push(request);
    }
    let mut count = 0;
    let start = Instant::now();
    let outcome = client.pipeline(&batch, |res| {
        assert_eq!(res.status, 204);
        count += 1;
        Ok(())
    });
    let elapsed = start.elapsed().as_micros();
    let status = match outcome {
        Ok(()) => "complete",
        // Linux can report expiration of SO_SNDTIMEO as EAGAIN.
        Err(e) if matches!(e.kind(), io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock) => "timeout",
        Err(e) => return Err(e),
    };
    let ready = client.can_send();
    let next = if ready {
        client.send(&ClientRequest::new("GET", "/next"))?
    } else {
        assert!(client.send(&ClientRequest::new("GET", "/forbidden")).is_err());
        let mut fresh = ClientConnection::new(TcpStream::connect(&authority)?, &authority, ClientOptions::default())?;
        fresh.send(&ClientRequest::new("GET", "/fresh"))?
    };
    assert_eq!(next.status, 204);
    println!("{status} {count} {} {elapsed}", ready as u8);
    Ok(())
}
