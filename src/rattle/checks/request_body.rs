use http11::{Request, RequestBody, Response, ServerOptions, ServerProtocol};
use std::io::{self, Read, Write};
use std::net::TcpListener;

fn event(text: &str) {
    println!("{text}");
    io::stdout().flush().unwrap();
}

fn handle(action: &str, request: Request, body: &mut RequestBody<'_>) -> Response {
    assert!(request.body.is_empty() && request.trailers.is_empty());
    if request.path() == "/next" {
        assert!(body.is_complete() && body.content_length() == Some(0));
        event("next");
        return Response::new(204, Vec::new());
    }
    event("head");
    assert!(!body.is_complete() && body.trailers().is_none());
    let mut first = [0; 1];
    body.read_exact(&mut first).unwrap();
    assert_eq!(first, [97]);
    event("first");
    match action {
        "drain" => {
            // Even a handler ignoring a failed drain cannot publish 200.
            if body.drain().is_err() {
                assert!(body.drain().is_err() && !body.is_complete());
                return Response::new(200, Vec::new());
            }
        }
        "read" => {
            let mut rest = Vec::new();
            body.read_to_end(&mut rest).unwrap();
            assert_eq!(rest, b"bc");
        }
        "stop" => {}
        _ => panic!("Unknown reader action"),
    }
    if let Some(fields) = body.trailers() {
        event(&format!("complete {}", fields.len()));
    } else {
        event("partial");
    }
    Response::new(200, Vec::new())
}

pub fn serve(action: &str) -> io::Result<()> {
    let listener = TcpListener::bind("127.0.0.1:0")?;
    event(&listener.local_addr()?.port().to_string());
    let (socket, _) = listener.accept()?;
    socket.set_nodelay(true)?;
    ServerProtocol::new(ServerOptions::default())?
        .serve_transport_streaming(socket, |req, body| handle(action, req, body))
        .ok_or_else(|| io::ErrorKind::InvalidData.into())
}
