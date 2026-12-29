//! A client for run.py on rustls with aws-lc, the library of spec/TLS.md.
use rustls::pki_types::{pem::PemObject, CertificateDer, ServerName};
use std::io::{ErrorKind, Read, Write};
use std::net::TcpStream;
use std::sync::Arc;
use std::time::{Duration, Instant};

fn look(data: &[u8]) -> Option<(Option<usize>, usize)> {
    let end = data.windows(4).position(|w| w == b"\r\n\r\n")?;
    let head = String::from_utf8_lossy(&data[..end]).to_lowercase();
    let length = head.split("\r\n").find_map(|line| line.strip_prefix("content-length:")?.trim().parse().ok());
    Some((length, data.len() - end - 4))
}

fn get(port: u16, host: &str, roots: &str, seconds: f64) -> String {
    let mut store = rustls::RootCertStore::empty();
    store.add(CertificateDer::from_pem_file(roots).unwrap()).unwrap();
    let mut config = rustls::ClientConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
        .with_safe_default_protocol_versions().unwrap().with_root_certificates(store).with_no_client_auth();
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    let mut tls = rustls::ClientConnection::new(Arc::new(config), ServerName::try_from(host.to_string()).unwrap()).unwrap();
    let mut tcp = TcpStream::connect(("127.0.0.1", port)).unwrap();
    tcp.set_nodelay(true).unwrap();
    // One deadline for the whole handshake, not one for each read.
    let end = Instant::now() + Duration::from_secs_f64(seconds);
    while tls.is_handshaking() {
        let left = end.saturating_duration_since(Instant::now());
        if left.is_zero() { return "refused".into(); }
        tcp.set_read_timeout(Some(left)).unwrap();
        let step = if tls.wants_write() { tls.write_tls(&mut tcp).map(|_| ()) } else {
            tls.read_tls(&mut tcp).and_then(|n| if n == 0 { Err(ErrorKind::UnexpectedEof.into()) } else { Ok(()) })
                .and_then(|_| tls.process_new_packets().map(|_| ()).map_err(std::io::Error::other))
        };
        if let Err(error) = step {
            let _ = tls.write_tls(&mut tcp); // the alert
            eprintln!("{error}");
            return "refused".into();
        }
    }
    tcp.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let mut stream = rustls::Stream::new(&mut tls, &mut tcp);
    let (mut data, mut piece) = (Vec::new(), [0; 16384]);
    let request = format!("GET / HTTP/1.1\r\nHost: {host}:{port}\r\nConnection: close\r\n\r\n");
    if stream.write_all(request.as_bytes()).is_err() { return "cut".into(); }
    loop {
        match stream.read(&mut piece) {
            // rustls gives this only for the close message. A cut is an error.
            Ok(0) => return match look(&data) { Some((None, body)) => format!("whole {body}"), _ => "cut".into() },
            Ok(n) => data.extend_from_slice(&piece[..n]),
            Err(error) => { eprintln!("{error}"); return "cut".into(); }
        }
        if let Some((Some(length), body)) = look(&data) { if body >= length { return format!("whole {body}"); } }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    println!("{}", get(args[0].parse().unwrap(), &args[1], &args[2], args[3].parse().unwrap()));
}
