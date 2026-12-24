use crate::message::{self, Head};
use crate::policy::Mode;
use std::io::{BufReader, Read, Write};
use std::net::{Shutdown, TcpStream};
use std::time::{Duration, Instant};

pub const PROTOCOL: message::Protocol<'static> = (b"fixture", Some(b"1"));
const AUTHORITY: &str = "localhost:18092";
const HANDOFF_SECONDS: u64 = 5;

pub fn serve(stream: &mut BufReader<TcpStream>, h: &Head, last: bool) -> Option<()> {
    let tunnel = h.method == "CONNECT";
    let accepted = if tunnel {
        if h.target != AUTHORITY {
            return crate::date::reject(stream.get_mut(), "403 Forbidden");
        }
        h.fields
                .iter()
                .any(|(k, v)| k == "host" && v.as_slice() == AUTHORITY.as_bytes())
    } else {
        h.nominates(b"upgrade") && matches!(h.protocols, 1 | 3)
    };
    if !accepted || last || h.close || h.expect || h.size != 0 || h.mode == Mode::Chunks {
        return crate::date::reject(stream.get_mut(), "400 Bad Request");
    }
    let response = if tunnel {
        format!("{}\r\n", crate::date::start("200 Connection Established")?)
    } else {
        String::from("HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n")
    };
    stream.get_mut().write_all(response.as_bytes()).ok()?;
    let until = Instant::now() + Duration::from_secs(HANDOFF_SECONDS);
    let mut block = [0u8; 8192];
    loop {
        let left = until.checked_duration_since(Instant::now())?;
        stream.get_ref().set_read_timeout(Some(left)).ok()?;
        let n = stream.read(&mut block).ok()?;
        if n == 0 {
            return Some(());
        }
        let left = until.checked_duration_since(Instant::now())?;
        stream.get_ref().set_write_timeout(Some(left)).ok()?;
        stream.get_mut().write_all(&block[..n]).ok()?;
    }
}

fn accept(reader: &mut BufReader<TcpStream>, tunnel: bool) -> Option<()> {
    let mut line = Vec::new();
    for _ in 0..17 {
        if !message::line(reader, &mut line, message::LINE_WIRE)? {
            return None;
        }
        let method = if tunnel { "CONNECT" } else { "GET" };
        let h = message::read_head_with_upgrade(reader, &line, Some(method), Some(PROTOCOL))?;
        if h.close {
            return None;
        }
        if tunnel && h.status / 100 == 2 {
            return Some(());
        }
        if h.status >= 200 {
            return None;
        }
        if h.status == 101 {
            if tunnel || !h.nominates(b"upgrade") {
                return None;
            }
            if h.fields.iter().any(|(k,_)| k == "transfer-encoding" || k == "content-length") {
                return None;
            }
            return (h.protocols == 1).then_some(());
        }
    }
    None
}

pub fn client(kind: &str, port: &str) -> Option<()> {
    if !matches!(port, "18092" | "18093" | "18094" | "18095") {
        return None;
    }
    let tunnel = match kind {
        "connect" => true,
        "upgrade" => false,
        _ => return None,
    };
    let addr = format!("127.0.0.1:{}", port);
    let mut socket = TcpStream::connect(addr.as_str()).ok()?;
    socket.set_read_timeout(Some(Duration::from_secs(HANDOFF_SECONDS))).ok()?;
    socket
        .set_write_timeout(Some(Duration::from_secs(HANDOFF_SECONDS)))
        .ok()?;
    let request = if tunnel {
        format!(
            "CONNECT localhost:{} HTTP/1.1\r\nHost: localhost:{}\r\n\r\n",
            port, port
        )
    } else {
        format!(
            "GET /handoff HTTP/1.1\r\nHost: localhost:{}\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n",
            port
        )
    };
    socket.write_all(request.as_bytes()).ok()?;
    let mut reader = BufReader::new(socket);
    accept(&mut reader, tunnel)?;
    let mut writer = reader.get_ref().try_clone().ok()?;
    let sender = std::thread::spawn(move || {
        let copied = std::io::copy(&mut std::io::stdin(), &mut writer);
        writer.shutdown(Shutdown::Write).is_ok() && copied.is_ok()
    });
    let mut block = [0u8; 8192];
    let mut out = std::io::stdout();
    loop {
        let n = reader.read(&mut block).ok()?;
        if n == 0 {
            break;
        }
        out.write_all(&block[..n]).ok()?;
        out.flush().ok()?;
    }
    if sender.join().ok()? { Some(()) } else { None }
}
