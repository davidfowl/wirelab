//! What it costs a server to have TLS in its own process, or in a helper process that
//! passes cleartext over a Unix socket. One connection, one request at a time, over
//! loopback. The CPU is that of the server and its helper, not of the client.
use rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer, ServerName};
use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::os::unix::net::UnixStream;
use std::sync::Arc;
use std::time::Instant;

const REQUEST: usize = 120;

fn serve(mut to: impl Read + Write, size: usize) {
    let (mut request, reply) = ([0; REQUEST], vec![b'r'; size]);
    while to.read_exact(&mut request).is_ok() { to.write_all(&reply).unwrap(); to.flush().unwrap(); }
}

/// Keeps this process on one processor.
fn pin(processor: usize) {
    unsafe {
        let mut set: libc::cpu_set_t = std::mem::zeroed();
        libc::CPU_SET(processor, &mut set);
        assert_eq!(libc::sched_setaffinity(0, size_of_val(&set), &set), 0);
    }
}

/// Runs `work` in a process of its own, on a processor of its own.
fn child(processor: usize, work: impl FnOnce()) {
    match unsafe { libc::fork() } {
        0 => { pin(processor); work(); unsafe { libc::_exit(0) } }
        n => assert!(n > 0),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let (place, size, folder) = (args[1].as_str(), args[2].parse::<usize>().unwrap(), &args[3]);
    let count = if size > 10_000 { 4000 } else { 30_000 };
    let pem = |name: &str| CertificateDer::from_pem_file(format!("{folder}/{name}")).unwrap();
    let key = PrivateKeyDer::from_pem_file(format!("{folder}/leaf.key")).unwrap();
    let config = Arc::new(rustls::ServerConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
        .with_safe_default_protocol_versions().unwrap().with_no_client_auth().with_single_cert(vec![pem("leaf.pem")], key).unwrap());
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let address = listener.local_addr().unwrap();
    let accept = move || { let peer = listener.accept().unwrap().0; peer.set_nodelay(true).unwrap(); peer };
    let secure = move |peer: TcpStream| rustls::StreamOwned::new(rustls::ServerConnection::new(config).unwrap(), peer);
    match place {
        "cleartext" => child(1, move || serve(accept(), size)),
        "inside" => child(1, move || serve(secure(accept()), size)),
        "beside" => {
            let (ours, theirs) = UnixStream::pair().unwrap();
            let far = theirs.try_clone().unwrap();
            child(1, move || { drop(theirs); serve(ours, size) });
            child(2, move || {
                let (mut tls, mut server, mut buffer) = (secure(accept()), far, vec![0; 1 << 16]);
                loop {
                    let Ok(got @ 1..) = tls.read(&mut buffer) else { break };
                    server.write_all(&buffer[..got]).unwrap();
                    let mut left = size;
                    while left > 0 {
                        let got = server.read(&mut buffer).unwrap();
                        tls.write_all(&buffer[..got]).unwrap();
                        left -= got;
                    }
                    tls.flush().unwrap();
                }
                server.shutdown(std::net::Shutdown::Both).unwrap();
            });
        }
        _ => panic!("cleartext, inside or beside"),
    }
    pin(0);
    let peer = TcpStream::connect(address).unwrap();
    peer.set_nodelay(true).unwrap();
    let run = |mut to: Box<dyn ReadWrite>| {
        let (request, mut reply) = ([b'q'; REQUEST], vec![0; size]);
        let start = Instant::now();
        for _ in 0..count { to.write_all(&request).unwrap(); to.flush().unwrap(); to.read_exact(&mut reply).unwrap(); }
        start.elapsed().as_secs_f64() * 1e6 / count as f64
    };
    let took = if place == "cleartext" { run(Box::new(peer)) } else {
        let mut roots = rustls::RootCertStore::empty();
        roots.add(pem("ca.pem")).unwrap();
        let client = rustls::ClientConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
            .with_safe_default_protocol_versions().unwrap().with_root_certificates(roots).with_no_client_auth();
        run(Box::new(rustls::StreamOwned::new(rustls::ClientConnection::new(Arc::new(client), ServerName::try_from("origin.test").unwrap()).unwrap(), peer)))
    };
    let mut usage: libc::rusage = unsafe { std::mem::zeroed() };
    while unsafe { libc::wait(std::ptr::null_mut()) } > 0 {}
    unsafe { libc::getrusage(libc::RUSAGE_CHILDREN, &mut usage) };
    let time = |t: libc::timeval| t.tv_sec as f64 * 1e6 + t.tv_usec as f64;
    println!("{place},{size},{took:.1},{:.1}", (time(usage.ru_utime) + time(usage.ru_stime)) / count as f64);
}

trait ReadWrite: Read + Write {}
impl<T: Read + Write> ReadWrite for T {}
