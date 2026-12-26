// One connection through hyper on a single thread. See ../README.md for the protocol with run.py.
use http_body_util::{BodyExt, Full};
use hyper::{Request, body::Bytes, client::conn::http1::{SendRequest, handshake}};
use hyper_util::rt::TokioIo;

async fn run(sender: &mut SendRequest<Full<Bytes>>, host: &str, name: &str, count: usize) {
    let size = match name { "large" => 65536, "trailer" => 48, _ => 13 };
    let (method, path) = if name == "post" { ("POST", "/small") } else { ("GET", &*format!("/{name}")) };
    for _ in 0..count {
        let body = if name == "post" { Bytes::from_static(b"hello, origin") } else { Bytes::new() };
        let request = Request::builder().method(method).uri(path).header("Host", host).body(Full::new(body)).unwrap();
        sender.ready().await.unwrap();
        let reply = sender.send_request(request).await.unwrap();
        assert_eq!(reply.status(), 200);
        let body = reply.into_body().collect().await.unwrap();
        assert!(name != "trailer" || body.trailers().unwrap()["x-sum"] == "48");
        assert_eq!(body.to_bytes().len(), size);
    }
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let host = format!("127.0.0.1:{}", args[1]);
    let runtime = tokio::runtime::Builder::new_current_thread().enable_io().build().unwrap();
    let mut sender = runtime.block_on(async {
        let socket = tokio::net::TcpStream::connect(&host).await.unwrap();
        socket.set_nodelay(true).unwrap();
        let (sender, connection) = handshake(TokioIo::new(socket)).await.unwrap();
        tokio::spawn(connection);
        sender
    });
    let mut line = String::new();
    runtime.block_on(run(&mut sender, &host, &args[2], args[3].parse().unwrap()));
    println!("ready");
    std::io::stdin().read_line(&mut line).unwrap();
    runtime.block_on(run(&mut sender, &host, &args[2], args[4].parse().unwrap()));
    println!("done");
    std::io::stdin().read_line(&mut line).unwrap();
}
