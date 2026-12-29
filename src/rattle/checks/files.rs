//! files PORT FILE [copy|long]. Replies with parts of one file (#417).
use http11::{Request, Response, Server, ServerOptions, ServerTransport, TimedRead};
use std::fs::File;
use std::io::{self, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::Arc;
use std::time::Duration;

/// A connection of the host's own, for which the server has to copy.
struct Hosted(TcpStream);

impl Read for Hosted {
    fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.0.read(bytes) }
}

impl Write for Hosted {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.write(bytes) }
    fn flush(&mut self) -> io::Result<()> { self.0.flush() }
}

impl TimedRead for Hosted {
    fn read_timeout(&self, timeout: Duration) -> io::Result<()> { self.0.set_read_timeout(Some(timeout)) }
}

impl ServerTransport for Hosted {
    fn write_timeout(&self, timeout: Duration) -> io::Result<()> { self.0.set_write_timeout(Some(timeout)) }
}

fn reply(request: &Request, path: &str, shared: &Arc<File>) -> io::Result<Response> {
    // /what/offset/length
    let part: Vec<&str> = request.path().split('/').collect();
    let number = |at: usize| part.get(at).and_then(|text| text.parse::<u64>().ok()).unwrap_or(0);
    let (offset, length) = (number(2), number(3) as usize);
    Ok(match part[1] {
        "health" => Response::text(200, "up"),
        "part" => Response::file(200, File::open(path)?, offset, length),
        "shared" => Response::file(200, shared.clone(), offset, length),
        "status" => Response::file(length, File::open(path)?, offset, 0),
        "unsendable" => Response::file(304, File::open(path)?, offset, length),
        "unusable" => Response::file(200, File::open("/")?, offset, length),
        "trailers" => {
            let mut reply = Response::file(200, File::open(path)?, offset, length);
            reply.trailers.push(("X-Note".to_owned(), b"end".to_vec()));
            reply
        }
        "field" => {
            let mut reply = Response::file(200, File::open(path)?, offset, length);
            reply.headers.push(("Content-Length".to_owned(), b"1".to_vec()));
            reply
        }
        "hints" => {
            let file = File::open(path)?;
            Response::early_hints("</a>; rel=preload", move || Response::file(200, file, offset, length))
        }
        _ => Response::new(404, Vec::new()),
    })
}

fn main() -> io::Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let (address, path) = (format!("127.0.0.1:{}", args[1]), args[2].clone());
    let shared = Arc::new(File::open(&path)?);
    // One deadline covers a whole reply, and "long" sends more than 4 GiB.
    let long = args.get(3).is_some_and(|word| word == "long");
    let options = ServerOptions { max_connections: 64, write_timeout: Duration::from_secs(if long { 60 } else { 1 }), ..ServerOptions::default() };
    let handler = move |request: Request| reply(&request, &path, &shared).unwrap_or_else(|_| Response::new(500, Vec::new()));
    if args.len() < 4 || long { return Server::bind(&address, options)?.serve(handler); }
    let protocol = Arc::new(http11::ServerProtocol::new(options)?);
    let handler = Arc::new(handler);
    for peer in TcpListener::bind(&address)?.incoming() {
        let (peer, protocol, handler) = (peer?, protocol.clone(), handler.clone());
        std::thread::spawn(move || protocol.serve_transport(Hosted(peer), |request| handler(request)));
    }
    Ok(())
}
