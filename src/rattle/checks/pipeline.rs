use http11::{ClientConnection, ClientOptions, ClientRequest};
use super::window::Trace;
use std::io::{self, BufRead, Write};
use std::net::TcpStream;
use std::time::Duration;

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
