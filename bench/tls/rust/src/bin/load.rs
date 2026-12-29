// load PORT clear|tls SIZE CONNECTIONS SECONDS reuse|new|resume FOLDER -> requests per second, median and p99 us
use std::{io::{Read, Write}, net::TcpStream, sync::Arc, time::{Duration, Instant}};
use rustls::pki_types::{pem::PemObject, CertificateDer, ServerName};
trait Rw: Read + Write {} impl<T: Read + Write> Rw for T {}
fn main() {
    let a: Vec<String> = std::env::args().collect();
    let (port, tls, size, conns, secs, how, folder) = (a[1].parse::<u16>().unwrap(), a[2] == "tls", a[3].parse::<usize>().unwrap(), a[4].parse::<usize>().unwrap(), a[5].parse::<f64>().unwrap(), a[6].clone(), &a[7]);
    let mut roots = rustls::RootCertStore::empty();
    roots.add(CertificateDer::from_pem_file(format!("{folder}/ca.pem")).unwrap()).unwrap();
    let threads: Vec<_> = (0..if how == "reuse" { 3 } else { 24 }).map(|_| { let roots = roots.clone(); let how = how.clone(); std::thread::spawn(move || {
        let mut p = rustls::crypto::aws_lc_rs::default_provider(); p.kx_groups.retain(|g| format!("{:?}", g.name()) == "X25519");
        let mut c = rustls::ClientConfig::builder_with_provider(Arc::new(p)).with_protocol_versions(&[&rustls::version::TLS13]).unwrap().with_root_certificates(roots).with_no_client_auth();
        if how != "resume" { c.resumption = rustls::client::Resumption::disabled(); }
        let c = Arc::new(c);
        let open = || -> Box<dyn Rw> { let s = TcpStream::connect(("127.0.0.1", port)).unwrap(); s.set_nodelay(true).unwrap();
            if tls { Box::new(rustls::StreamOwned::new(rustls::ClientConnection::new(c.clone(), ServerName::try_from("origin.test").unwrap()).unwrap(), s)) } else { Box::new(s) } };
        let (request, mut reply, mut times) = ([b'q'; 120], vec![0; size], vec![]);
        let end = Instant::now() + Duration::from_secs_f64(secs); let mut done = 0u64;
        if how == "reuse" {
            let mut all: Vec<_> = (0..conns / 3).map(|_| open()).collect();
            while Instant::now() < end { let t = Instant::now(); for s in &mut all { s.write_all(&request).unwrap(); s.flush().unwrap(); } for s in &mut all { s.read_exact(&mut reply).unwrap(); done += 1; } times.push(t.elapsed().as_secs_f64() * 1e6); }
        } else { while Instant::now() < end { let t = Instant::now(); let mut s = open(); s.write_all(&request).unwrap(); s.flush().unwrap(); s.read_exact(&mut reply).unwrap(); done += 1; times.push(t.elapsed().as_secs_f64() * 1e6); } }
        (done, times) }) }).collect();
    let (mut done, mut times) = (0, vec![]); for t in threads { let (d, x) = t.join().unwrap(); done += d; times.extend(x); }
    times.sort_by(f64::total_cmp); println!("{} {:.1} {:.1}", done, times[times.len() / 2], times[times.len() * 99 / 100]);
}
