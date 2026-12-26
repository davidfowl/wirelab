// One connection through our Rattle client. See bench/clients/README.md for the protocol with run.py.
use http11::{ClientConnection, ClientOptions, ClientRequest};
use std::io::{self, BufRead};
use std::net::TcpStream;

fn run(client: &mut ClientConnection, name: &str, count: usize) -> io::Result<()> {
    let size = match name { "large" => 65536, "trailer" => 48, _ => 13 };
    let path = if name == "post" { "/small".to_owned() } else { format!("/{name}") };
    for _ in 0..count {
        let mut request = ClientRequest::new(if name == "post" { "POST" } else { "GET" }, &path);
        if name == "post" { request.body = b"hello, origin"; }
        let reply = client.send(&request)?;
        let trailer = name != "trailer" || reply.trailers.len() == 1 && reply.trailers[0].1 == b"48";
        if reply.status != 200 || reply.body.len() != size || !trailer { return Err(io::ErrorKind::InvalidData.into()); }
    }
    Ok(())
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let host = format!("127.0.0.1:{}", args[1]);
    let socket = TcpStream::connect(host.as_str())?;
    socket.set_nodelay(true)?;
    let mut client = ClientConnection::new(socket, &host, ClientOptions::default())?;
    let mut line = String::new();
    run(&mut client, &args[2], args[3].parse().unwrap())?;
    println!("ready");
    io::stdin().lock().read_line(&mut line)?;
    run(&mut client, &args[2], args[4].parse().unwrap())?;
    println!("done");
    io::stdin().lock().read_line(&mut line)?;
    Ok(())
}
