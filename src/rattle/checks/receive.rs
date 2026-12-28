// Host for tests/library/received.py. Every upload is taken in pieces.
use http11::{Request, RequestBody, Response, Server, ServerOptions, ServerProtocol, UploadPiece};
use std::io::Read;
use std::net::TcpListener;

fn echo(mut content: Vec<u8>) -> Response {
    Response::receive(move |piece| {
        content.extend_from_slice(piece.content);
        piece.trailers.map(|_| Response::new(200, std::mem::take(&mut content)))
    })
}

fn reply(request: Request, input: &mut RequestBody<'_>) -> Response {
    match request.path() {
        "/" => Response::text(200, "Hello World!"),
        "/echo" => echo(Vec::new()),
        // The handler takes some of it before it asks for the rest.
        "/after" => {
            let mut start = [0; 3];
            if input.read_exact(&mut start).is_err() { return Response::text(500, ""); }
            echo(start.to_vec())
        }
        "/drained" => {
            let _ = input.drain();
            Response::receive(|piece| {
                assert!(piece.content.is_empty());
                piece.trailers.map(|fields| Response::text(200, if fields.len() == 2 { "both" } else { "none" }))
            })
        }
        // Reply as soon as a piece holds "!", without the rest.
        "/early" => Response::receive(|piece| piece.content.contains(&b'!').then(|| Response::text(200, "early"))),
        "/fields" => Response::receive(|piece: UploadPiece<'_>| piece.trailers.map(|fields| {
            let names: Vec<_> = fields.iter().map(|field| field.0.to_lowercase()).collect();
            Response::new(200, names.join(" ").into_bytes())
        })),
        // The reply is made in pieces too.
        "/down" => {
            let mut size = 0;
            Response::receive(move |piece| {
                size += piece.content.len();
                piece.trailers.map(|_| {
                    let mut left = size;
                    Response::pieces(200, Some(size), move |out| {
                        out.resize(left.min(65536), b'd');
                        left -= out.len();
                        Ok(left > 0)
                    })
                })
            })
        }
        "/none" => Response::receive(|_| None),
        "/again" => Response::receive(|piece| piece.trailers.map(|_| echo(Vec::new()))),
        "/both" => {
            let mut response = echo(Vec::new());
            response.body.extend_from_slice(b"abc");
            response
        }
        _ => Response::text(404, ""),
    }
}

pub fn listen(port: &str) -> std::io::Result<()> {
    Server::bind(&format!("127.0.0.1:{port}"), ServerOptions::default())?.serve_streaming(reply)
}

// The caller accepts and owns each socket, one after the other. Here a slow
// client keeps the caller's thread.
pub fn accept(port: &str) -> std::io::Result<()> {
    let server = ServerProtocol::new(ServerOptions::default())?;
    for socket in TcpListener::bind(format!("127.0.0.1:{port}"))?.incoming() {
        let _ = server.serve_transport_streaming(socket?, reply);
    }
    Ok(())
}
