// Host for tests/library/shared_replies.py. /shared/CASE/SIZE returns content the program keeps.
use http11::{Request, Response, Server, ServerOptions};
use std::sync::Arc;

fn reply(request: Request) -> Response {
    let mut parts = request.path().split('/').skip(2);
    let case = parts.next().unwrap_or("");
    let size = parts.next().and_then(|text| text.parse::<usize>().ok()).unwrap_or(0);
    let content = Arc::new((0..size).map(|index| (index % 251) as u8).collect::<Vec<u8>>());
    if case == "hint" {
        return Response::early_hints("</a.css>", move || Response::shared(200, content));
    }
    let mut response = Response::shared(if case == "none" { 204 } else { 200 }, content);
    if case == "body" { response.body.extend_from_slice(b"abc"); }
    if case == "tail" { response.trailers.push(("X-End".to_owned(), b"yes".to_vec())); }
    response
}

pub fn listen(port: &str) -> std::io::Result<()> {
    // The same limit as the Blood program, so one test can expect the close.
    let options = ServerOptions { max_requests: 2, workers: 4, ..ServerOptions::default() };
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(reply)
}
