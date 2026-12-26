// Isolated process only. Fatal mode is chosen by the parent at startup.
use http11::{Response, Server, ServerOptions};
use std::io;
use std::time::Duration;

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let port = &args[1];
    let fatal = args[2] == "fatal";
    let options = ServerOptions {
        workers: 4, max_body_bytes: 1, max_buffered_body_bytes: 4,
        ..ServerOptions::default()
    };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?.graceful(Duration::from_secs(1))?;
    // The handler reads the body, so a waiting upload holds its worker.
    server.serve_streaming(|request, input| {
        let mut body = Vec::new();
        if io::Read::read_to_end(input, &mut body).is_err() { return Response::new(400, Vec::new()); }
        if fatal { panic!("worker recovery test"); }
        if request.path() == "/partial" {
            return Response::stream(200, Some(2), |body| {
                body.write(b"x")?;
                Err(io::ErrorKind::Other.into())
            });
        }
        Response::new(200, body)
    })?;
    Ok(())
}
