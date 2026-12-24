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
        let options = ClientOptions { max_interim: 1, ..ClientOptions::default() };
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
            Err(e) if e.kind() == io::ErrorKind::InvalidData => write!(out, "failed {fetched} -")?,
            Err(e) => return Err(e),
        }
        assert!(trace.dropped.get());
        write!(out, " ")?;
        for byte in trace.sent.borrow().iter() { write!(out, "{byte:02x}")?; }
        writeln!(out)?;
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
