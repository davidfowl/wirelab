// The script supplies a transport, never an expected status or payload.
use super::window::Trace;
use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::io::{self, BufRead, Read, Write};
use std::net::TcpStream;

fn preflight() -> io::Result<()> {
    let trace = Trace::default();
    let mut client = ClientConnection::new(trace.peer(1, "-", false)?, "origin.test", ClientOptions::default())?;
    assert!(matches!(client.open_tunnel(), Err(e) if e.kind() == io::ErrorKind::InvalidInput));
    for protocol in ["", "/1", "chat/", "chat/1/2", "two,chat", " chat", "chat\r\n"] {
        assert!(matches!(client.upgrade("/", protocol), Err(e) if e.kind() == io::ErrorKind::InvalidInput));
    }
    assert!(client.upgrade("*", "chat").is_err());
    assert!(client.upgrade("/bad%", "chat").is_err());
    assert!(client.can_send() && trace.sent.borrow().is_empty() && !trace.dropped.get());
    drop(client);
    assert!(trace.dropped.get());
    Ok(())
}

fn batch<T: http11::ClientTransport>(client: &mut ClientConnection<T>) -> (usize, bool) {
    let requests = [ClientRequest::new("HEAD", "/1"), ClientRequest::new("GET", "/2")];
    let mut delivered = 0;
    let result = client.pipeline(&requests, |_| {
        delivered += 1;
        Ok(())
    });
    (delivered, result.is_ok())
}

pub fn run() -> io::Result<()> {
    preflight()?;
    let mut out = io::stdout();
    for line in io::stdin().lock().lines() {
        let row = line?;
        let mut fields = row.split_ascii_whitespace();
        let op = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        let width = fields.next().and_then(|n| n.parse().ok()).ok_or(io::ErrorKind::InvalidInput)?;
        let hex = fields.next().ok_or(io::ErrorKind::InvalidInput)?;
        if fields.next().is_some() { return Err(io::ErrorKind::InvalidInput.into()); }

        let trace = Trace::default();
        let allow_connect_close = op.starts_with("compat-");
        let op = op.strip_prefix("compat-").unwrap_or(op);
        let options = ClientOptions { max_interim: 1, allow_connect_close, ..ClientOptions::default() };
        let peer = trace.peer(width, hex, false)?;
        let mut client = ClientConnection::new(peer, "origin.test:443", options)?;
        let op = if let Some(kind) = op.strip_prefix("batch-") {
            let (count, ok) = batch(&mut client);
            write!(out, "{} {} {} ", count, ok as u8, client.can_send() as u8)?;
            kind
        } else { op };
        let retired = !client.can_send();
        // Attempt the switch even after retirement. The transport log must
        // contain only the original batch in that case.
        let result = match op {
            "connect" => client.open_tunnel(),
            "upgrade" => client.upgrade("/chat", "chat/Ab"),
            "bare" => client.upgrade("/chat", "chat"),
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        };
        let fetched = trace.fetched.get();
        assert!(!client.can_send());
        assert!(matches!(client.send(&ClientRequest::new("GET", "/again")),
                         Err(e) if e.kind() == io::ErrorKind::NotConnected));
        assert!(matches!(client.open_tunnel(), Err(e) if e.kind() == io::ErrorKind::NotConnected));
        drop(client);
        match result {
            Ok(mut owner) => {
                assert!(!trace.dropped.get());
                assert_eq!(trace.timeout.get(), options.read_timeout);
                assert!(!owner.headers.iter().any(|(k, _)| k == "x-interim"));
                owner.write_all(&[0, 255])?;
                write!(out, "{} {fetched} ", owner.status)?;
                assert_eq!(owner.read(&mut [])?, 0);
                assert_eq!(trace.fetched.get(), fetched);
                let mut buffer = [0; 3];
                let mut empty = true;
                loop {
                    let n = owner.read(&mut buffer)?;
                    if n == 0 { break; }
                    empty = false;
                    for byte in &buffer[..n] { write!(out, "{byte:02x}")?; }
                }
                if empty { write!(out, "-")?; }
            }
            Err(e) if retired && e.kind() == io::ErrorKind::NotConnected => write!(out, "blocked {fetched} -")?,
            Err(e) if matches!(e.kind(), io::ErrorKind::InvalidData | io::ErrorKind::UnexpectedEof) => write!(out, "failed {fetched} -")?,
            Err(e) => return Err(e),
        }
        assert!(trace.dropped.get());
        write!(out, " ")?;
        for byte in trace.sent.borrow().iter() { write!(out, "{byte:02x}")?; }
        writeln!(out)?;
    }
    Ok(())
}

// Contact only the loopback observer. It can serve two local responses
// before acting as a CONNECT proxy. The inner application ends on EOF.
pub fn tunnel(proxy: &str, destination: &str, allow_connect_close: bool) -> io::Result<()> {
    let port = proxy.parse::<u16>().map_err(|_| io::ErrorKind::InvalidInput)?;
    let socket = TcpStream::connect(("127.0.0.1", port))?;
    let options = ClientOptions { allow_connect_close, ..ClientOptions::default() };
    let mut client = ClientConnection::new(socket, &format!("localhost:{port}"), options)?;
    assert_eq!(batch(&mut client), (2, true));
    match client.open_tunnel_to(destination) {
        Ok(mut owner) => {
            assert!(!client.can_send());
            drop(client);
            println!("switched {}", owner.status);
            io::copy(&mut io::stdin(), &mut owner)?;
            io::copy(&mut owner, &mut io::stdout())?;
        }
        Err(e) if e.kind() == io::ErrorKind::InvalidInput && client.can_send() => {
            assert_eq!(batch(&mut client), (2, true));
            println!("invalid");
        }
        Err(e) if matches!(e.kind(), io::ErrorKind::InvalidData | io::ErrorKind::UnexpectedEof) && !client.can_send() => println!("refused"),
        Err(e) => return Err(e),
    }
    Ok(())
}

pub fn echo(kind: &str, port: &str) -> io::Result<()> {
    let socket = TcpStream::connect(format!("127.0.0.1:{port}").as_str())?;
    let mut client = ClientConnection::new(socket, &format!("localhost:{port}"), ClientOptions::default())?;
    let kind = if let Some(next) = kind.strip_prefix("batch-") {
        assert_eq!(batch(&mut client), (2, true));
        assert!(client.can_send());
        next
    } else { kind };
    let mut owner = match kind {
        "connect" => client.open_tunnel()?,
        "upgrade" => client.upgrade("/handoff", "fixture/1")?,
        _ => return Err(io::ErrorKind::InvalidInput.into()),
    };
    drop(client);
    let mut writer = owner.writer()?;
    let mut data = Vec::new();
    io::stdin().read_to_end(&mut data)?;
    let mut output = vec![0; data.len()];
    std::thread::scope(|scope| -> io::Result<()> {
        let send = scope.spawn(move || writer.write_all(&data));
        owner.read_exact(&mut output)?;
        send.join().map_err(|_| io::ErrorKind::Other)?
    })?;
    owner.shutdown_write()?;
    assert_eq!(owner.read(&mut [0])?, 0);
    io::stdout().write_all(&output)
}

// Stop the peer at a byte offset, including resets in the middle of a
// successful switching head. Drop must have exactly one owner.
fn terminal_controls() -> io::Result<()> {
    use std::time::Duration;
    let limit = Duration::from_millis(20);
    // Every script has a valid final waiting. No error may give it to
    // the protocol owner, and a failed send must not start a read.
    for op in ["connect", "upgrade", "single"] {
        let reply = match op {
            "connect" => "HTTP/1.1 200 OK\r\n\r\n",
            "upgrade" => "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n",
            _ => "HTTP/1.1 204 No Content\r\n\r\n",
        };
        let hex: String = reply.bytes().map(|b| format!("{b:02x}")).collect();
        for mode in ["late", "late-flush", "flush", "zero", "late-read"] {
            let mut trace = Trace { delayed: limit * 2, ..Trace::default() };
            let mut options = ClientOptions::default();
            if mode == "late-read" {
                trace.read_delay = trace.delayed;
                options.read_timeout = limit;
            } else {
                trace.write_fault.set(Some(mode));
                if mode == "late" { trace.write_width = Some(3); }
                if mode.starts_with("late") { options.write_timeout = limit; }
            }
            let peer = trace.peer(8192, &hex, false)?;
            let mut client = ClientConnection::new(peer, "origin.test:443", options)?;
            let result = match op {
                "connect" => client.open_tunnel().map(drop),
                "upgrade" => client.upgrade("/chat", "chat/Ab").map(drop),
                _ => client.send(&ClientRequest::new("GET", "/")).map(drop),
            };
            let expected = match mode {
                "flush" => io::ErrorKind::BrokenPipe,
                "zero" => io::ErrorKind::WriteZero,
                _ => io::ErrorKind::TimedOut,
            };
            assert_eq!(result.unwrap_err().kind(), expected);
            assert_eq!(trace.fetched.get(), if mode == "late-read" { reply.len() } else { 0 });
            if mode == "late" { assert_eq!(trace.sent.borrow().len(), 3); }
            assert!(trace.dropped.get() && !client.can_send());
        }
    }
    Ok(())
}

pub fn retirement() -> io::Result<()> {
    terminal_controls()?;
    let mut out = io::stdout();
    for row in io::stdin().lock().lines() {
        let line = row?;
        let mut fields = line.split_ascii_whitespace();
        let op = fields.next().unwrap();
        let width: usize = fields.next().unwrap().parse().unwrap();
        let cut = fields.next().unwrap();
        let trace = Trace {
            write_width: Some(width),
            write_cut: if cut == "-" { None } else { Some(cut.parse().unwrap()) },
            ..Trace::default()
        };
        let peer = trace.peer(width, fields.next().unwrap(), true)?;
        let mut client = ClientConnection::new(peer, "origin.test:443", ClientOptions::default())?;
        let result = match op {
            "connect" => client.open_tunnel(),
            "upgrade" => client.upgrade("/chat", "chat/Ab"),
            _ => return Err(io::ErrorKind::InvalidInput.into()),
        };
        assert!(!client.can_send());
        let fetched = trace.fetched.get();
        let before = trace.dropped.get();
        assert!(matches!(client.open_tunnel(), Err(e) if e.kind() == io::ErrorKind::NotConnected));
        drop(client);
        let outcome = match result {
            Ok(owner) => { assert!(!trace.dropped.get()); drop(owner); "switched" }
            Err(e) => match e.kind() {
                io::ErrorKind::BrokenPipe => "write",
                io::ErrorKind::ConnectionReset => "read",
                io::ErrorKind::InvalidData | io::ErrorKind::UnexpectedEof => "refused",
                _ => return Err(e),
            }
        };
        write!(out, "{outcome} {fetched} {} {} ", before as u8, trace.dropped.get() as u8)?;
        if trace.sent.borrow().is_empty() { write!(out, "-")?; }
        for byte in trace.sent.borrow().iter() { write!(out, "{byte:02x}")?; }
        writeln!(out)?;
    }
    Ok(())
}
