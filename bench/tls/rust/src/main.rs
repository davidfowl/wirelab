//! What TLS costs each end: CPU for a handshake, a request and a large reply, and
//! memory for an idle connection. Both ends run in this process and pass bytes
//! through memory, so no kernel or network time is counted.
use std::cell::RefCell;
use std::collections::VecDeque;
use std::hint::black_box;
use std::io::{self, Read, Write};
use std::rc::Rc;
use std::sync::{Arc, Mutex};

type Queue = Rc<RefCell<VecDeque<u8>>>;

struct Pipe { from: Queue, to: Queue }

impl Read for Pipe {
    fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
        let mut from = self.from.borrow_mut();
        if from.is_empty() { return Err(io::ErrorKind::WouldBlock.into()); }
        from.read(out)
    }
}

impl Write for Pipe {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> { self.to.borrow_mut().extend(data); Ok(data.len()) }
    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

/// One end of a connection.
trait End {
    /// Goes on with the handshake as far as the bytes allow. True when it is over.
    fn shake(&mut self) -> bool;
    fn send(&mut self, data: &[u8]);
    fn take(&mut self, out: &mut [u8]) -> usize;
    fn resumed(&self) -> bool;
}

type Maker = Box<dyn Fn(bool, Pipe) -> Box<dyn End>>;

// rustls

struct Rustls { tls: rustls::Connection, pipe: Pipe }

impl Rustls {
    fn pump(&mut self) {
        while self.tls.wants_write() { self.tls.write_tls(&mut self.pipe).unwrap(); }
    }
}

impl End for Rustls {
    fn shake(&mut self) -> bool {
        self.pump();
        while self.tls.read_tls(&mut self.pipe).is_ok() { self.tls.process_new_packets().unwrap(); }
        self.pump();
        !self.tls.is_handshaking()
    }
    fn send(&mut self, data: &[u8]) {
        let mut rest = data;
        while !rest.is_empty() { rest = &rest[self.tls.writer().write(rest).unwrap()..]; self.pump(); }
    }
    fn take(&mut self, out: &mut [u8]) -> usize {
        let mut got = 0;
        loop {
            match self.tls.reader().read(&mut out[got..]) {
                Ok(0) => return got,
                Ok(n) => { got += n; if got == out.len() { return got; } }
                Err(_) => {
                    if self.tls.read_tls(&mut self.pipe).is_err() { return got; }
                    self.tls.process_new_packets().unwrap();
                }
            }
        }
    }
    fn resumed(&self) -> bool { self.tls.handshake_kind() == Some(rustls::HandshakeKind::Resumed) }
}

fn rustls_maker(provider: rustls::crypto::CryptoProvider, group: &str, folder: &str, resume: bool) -> Maker {
    use rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer, ServerName};
    let mut provider = provider;
    provider.kx_groups.retain(|g| format!("{:?}", g.name()) == group);
    assert_eq!(provider.kx_groups.len(), 1, "no such group");
    let provider = Arc::new(provider);
    let mut roots = rustls::RootCertStore::empty();
    roots.add(CertificateDer::from_pem_file(format!("{folder}/ca.pem")).unwrap()).unwrap();
    let mut client = rustls::ClientConfig::builder_with_provider(provider.clone())
        .with_protocol_versions(&[&rustls::version::TLS13]).unwrap()
        .with_root_certificates(roots).with_no_client_auth();
    if !resume { client.resumption = rustls::client::Resumption::disabled(); }
    let chain = vec![CertificateDer::from_pem_file(format!("{folder}/leaf.pem")).unwrap()];
    let key = PrivateKeyDer::from_pem_file(format!("{folder}/leaf.key")).unwrap();
    let mut server = rustls::ServerConfig::builder_with_provider(provider)
        .with_protocol_versions(&[&rustls::version::TLS13]).unwrap()
        .with_no_client_auth().with_single_cert(chain, key).unwrap();
    if !resume { server.send_tls13_tickets = 0; }
    let (client, server) = (Arc::new(client), Arc::new(server));
    Box::new(move |is_client, pipe| {
        let tls: rustls::Connection = if is_client {
            rustls::ClientConnection::new(client.clone(), ServerName::try_from("origin.test").unwrap()).unwrap().into()
        } else {
            rustls::ServerConnection::new(server.clone()).unwrap().into()
        };
        Box::new(Rustls { tls, pipe })
    })
}

// OpenSSL

struct OpenSsl(openssl::ssl::SslStream<Pipe>);

impl End for OpenSsl {
    fn shake(&mut self) -> bool {
        match self.0.do_handshake() {
            Ok(()) => true,
            Err(e) if e.code() == openssl::ssl::ErrorCode::WANT_READ => false,
            Err(e) => panic!("{e}"),
        }
    }
    fn send(&mut self, data: &[u8]) { self.0.write_all(data).unwrap(); }
    fn take(&mut self, out: &mut [u8]) -> usize {
        let mut got = 0;
        while got < out.len() {
            match self.0.ssl_read(&mut out[got..]) { Ok(n) => got += n, Err(_) => break }
        }
        got
    }
    fn resumed(&self) -> bool { self.0.ssl().session_reused() }
}

fn openssl_maker(group: &str, folder: &str, resume: bool) -> Maker {
    use openssl::ssl::*;
    let mut client = SslConnector::builder(SslMethod::tls_client()).unwrap();
    client.set_ca_file(format!("{folder}/ca.pem")).unwrap();
    let kept: Arc<Mutex<Option<SslSession>>> = Arc::default();
    if resume {
        client.set_session_cache_mode(SslSessionCacheMode::CLIENT | SslSessionCacheMode::NO_INTERNAL);
        let keep = kept.clone();
        client.set_new_session_callback(move |_, session| *keep.lock().unwrap() = Some(session));
    }
    let mut server = SslContext::builder(SslMethod::tls_server()).unwrap();
    server.set_certificate_chain_file(format!("{folder}/leaf.pem")).unwrap();
    server.set_private_key_file(format!("{folder}/leaf.key"), SslFiletype::PEM).unwrap();
    if !resume { server.set_num_tickets(0).unwrap(); }
    client.set_mode(SslMode::RELEASE_BUFFERS);
    server.set_mode(SslMode::RELEASE_BUFFERS);
    client.set_groups_list(group).unwrap();
    server.set_groups_list(group).unwrap();
    client.set_min_proto_version(Some(SslVersion::TLS1_3)).unwrap();
    server.set_min_proto_version(Some(SslVersion::TLS1_3)).unwrap();
    let (client, server) = (client.build(), server.build());
    Box::new(move |is_client, pipe| {
        let ssl = if is_client {
            let mut ssl = client.configure().unwrap().into_ssl("origin.test").unwrap();
            // The session belongs to this very context.
            if let Some(session) = kept.lock().unwrap().take() { unsafe { ssl.set_session(&session).unwrap(); } }
            ssl.set_connect_state();
            ssl
        } else {
            let mut ssl = Ssl::new(&server).unwrap();
            ssl.set_accept_state();
            ssl
        };
        Box::new(OpenSsl(SslStream::new(ssl, pipe).unwrap()))
    })
}

/// OpenSSL does not resume a session whose connection was dropped without this.
impl Drop for OpenSsl {
    fn drop(&mut self) { self.0.set_shutdown(openssl::ssl::ShutdownState::SENT | openssl::ssl::ShutdownState::RECEIVED); }
}

// The measurements

fn cpu() -> f64 {
    let mut t = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    unsafe { libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, &mut t) };
    t.tv_sec as f64 * 1e6 + t.tv_nsec as f64 / 1e3
}

fn held() -> f64 {
    let info = unsafe { libc::mallinfo2() };
    (info.uordblks + info.hblkhd) as f64
}

/// A connection, and the CPU microseconds that each end spent on its handshake.
fn connect(make: &Maker) -> (Box<dyn End>, Box<dyn End>, [f64; 2]) {
    let (up, down): (Queue, Queue) = Default::default();
    let start = cpu();
    let mut client = make(true, Pipe { from: down.clone(), to: up.clone() });
    let middle = cpu();
    let mut server = make(false, Pipe { from: up, to: down });
    let mut spent = [middle - start, cpu() - middle];
    let (mut a, mut b) = (false, false);
    for _ in 0..10 {
        let start = cpu();
        if !a { a = client.shake(); }
        let middle = cpu();
        if !b { b = server.shake(); }
        spent[0] += middle - start;
        spent[1] += cpu() - middle;
        if a && b { break; }
    }
    assert!(a && b);
    (client, server, spent)
}

fn exchange(client: &mut dyn End, server: &mut dyn End, buffer: &mut [u8], size: usize) {
    let request = [b'q'; 120];
    client.send(&request);
    assert_eq!(server.take(&mut buffer[..request.len()]), request.len());
    server.send(&buffer[buffer.len() - size..]);
    assert_eq!(client.take(&mut buffer[..size]), size);
    black_box(&buffer);
}

fn median(mut values: Vec<f64>) -> f64 { values.sort_by(f64::total_cmp); values[values.len() / 2] }

#[allow(deprecated)]
fn main() {
    let args: Vec<String> = std::env::args().collect();
    let [_, library, group, folder] = &args[..] else { panic!("LIBRARY GROUP CERTIFICATES") };
    let maker = |resume| match library.as_str() {
        "rustls-aws-lc" => rustls_maker(rustls::crypto::aws_lc_rs::default_provider(), group, folder, resume),
        "rustls-ring" => rustls_maker(rustls::crypto::ring::default_provider(), group, folder, resume),
        "openssl" => openssl_maker(group, folder, resume),
        _ => panic!("unknown library"),
    };
    let mut buffer = vec![b'r'; 1 << 20];
    let mut out = vec![];
    for resume in [false, true] {
        let make = maker(resume);
        let (mut client_us, mut server_us) = (vec![], vec![]);
        for round in 0..600 {
            let (mut client, mut server, spent) = connect(&make);
            exchange(&mut *client, &mut *server, &mut buffer, 150);
            assert_eq!(client.resumed(), resume && round > 0);
            if round >= 100 { client_us.push(spent[0]); server_us.push(spent[1]); }
        }
        out.push(median(client_us));
        out.push(median(server_us));
    }
    let make = maker(false);
    let (mut client, mut server, _) = connect(&make);
    for (size, count) in [(150, 2000), (65536, 200)] {
        let times = (0..21).map(|_| {
            let start = cpu();
            for _ in 0..count { exchange(&mut *client, &mut *server, &mut buffer, size); }
            (cpu() - start) / count as f64
        }).collect();
        out.push(median(times));
    }
    let count = 500;
    let mut clients = Vec::with_capacity(count);
    let mut servers = Vec::with_capacity(count);
    let before = held();
    for _ in 0..count {
        let (mut client, mut server, _) = connect(&make);
        exchange(&mut *client, &mut *server, &mut buffer, 150);
        clients.push(client);
        servers.push(server);
    }
    let both = held();
    drop(clients);
    let one = held();
    out.push((both - one) / count as f64 / 1024.0);
    out.push((one - before) / count as f64 / 1024.0);
    println!("{library},{group},{}", out.iter().map(|v| format!("{v:.1}")).collect::<Vec<_>>().join(","));
}
