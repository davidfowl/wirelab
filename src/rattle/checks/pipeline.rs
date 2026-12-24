use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::io;
use std::net::TcpStream;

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
