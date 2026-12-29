//! Can the reader tell a peer that ended with the close message from a connection that was cut?
use rustls::pki_types::{pem::PemObject, CertificateDer, PrivateKeyDer, ServerName};
use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::sync::Arc;

fn say(library: &str, clean: bool, result: std::io::Result<usize>) {
    let result = match result { Ok(0) => "end".into(), Ok(n) => format!("{n} bytes"), Err(e) => format!("error: {e}") };
    println!("{library}, {}: {result}", if clean { "close message" } else { "cut" });
}

fn main() {
    let folder = std::env::args().nth(1).unwrap();
    let pem = |name: &str| CertificateDer::from_pem_file(format!("{folder}/{name}")).unwrap();
    for clean in [true, false] {
        let (near, far) = UnixStream::pair().unwrap();
        let key = PrivateKeyDer::from_pem_file(format!("{folder}/leaf.key")).unwrap();
        let config = rustls::ServerConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
            .with_safe_default_protocol_versions().unwrap().with_no_client_auth().with_single_cert(vec![pem("leaf.pem")], key).unwrap();
        let peer = std::thread::spawn(move || {
            let mut tls = rustls::StreamOwned::new(rustls::ServerConnection::new(Arc::new(config)).unwrap(), far);
            tls.write_all(b"body").unwrap();
            tls.flush().unwrap();
            let _ = tls.read(&mut [0; 1]);
            if clean { tls.conn.send_close_notify(); tls.flush().unwrap(); }
        });
        let mut roots = rustls::RootCertStore::empty();
        roots.add(pem("ca.pem")).unwrap();
        let config = rustls::ClientConfig::builder_with_provider(Arc::new(rustls::crypto::aws_lc_rs::default_provider()))
            .with_safe_default_protocol_versions().unwrap().with_root_certificates(roots).with_no_client_auth();
        let mut tls = rustls::StreamOwned::new(rustls::ClientConnection::new(Arc::new(config), ServerName::try_from("origin.test").unwrap()).unwrap(), near);
        let mut data = [0; 4];
        tls.read_exact(&mut data).unwrap();
        tls.write_all(b"x").unwrap();
        peer.join().unwrap();
        say("rustls", clean, tls.read(&mut data));
    }
    use openssl::ssl::*;
    for clean in [true, false] {
        let (near, far) = UnixStream::pair().unwrap();
        let inner = folder.clone();
        let peer = std::thread::spawn(move || {
            let mut server = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls()).unwrap();
            server.set_certificate_chain_file(format!("{inner}/leaf.pem")).unwrap();
            server.set_private_key_file(format!("{inner}/leaf.key"), SslFiletype::PEM).unwrap();
            let mut tls = server.build().accept(far).unwrap();
            tls.write_all(b"body").unwrap();
            let _ = tls.read(&mut [0; 1]);
            if clean { let _ = tls.shutdown(); }
        });
        let mut client = SslConnector::builder(SslMethod::tls_client()).unwrap();
        client.set_ca_file(format!("{folder}/ca.pem")).unwrap();
        let mut tls = client.build().connect("origin.test", near).unwrap();
        let mut data = [0; 4];
        tls.read_exact(&mut data).unwrap();
        tls.write_all(b"x").unwrap();
        peer.join().unwrap();
        say("OpenSSL", clean, tls.ssl_read(&mut data).or_else(|e| if e.code() == ErrorCode::ZERO_RETURN { Ok(0) } else { Err(std::io::Error::other(e.to_string())) }));
    }
}
