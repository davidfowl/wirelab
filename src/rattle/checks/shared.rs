// Host for tests/library/shared_replies.py and pieces.py. /shared/CASE/SIZE returns
// content the program keeps, and /pieces/CASE/SIZE makes it as the client takes it.
use http11::{Request, Response, Server, ServerOptions};
use std::sync::Arc;

const PIECE: usize = 65536;

fn pieces(case: &str, size: usize) -> Response {
    let length = if matches!(case, "open" | "tail" | "fail" | "none") { None } else { Some(size) };
    let name = case.to_owned();
    let mut made = 0;
    let mut response = Response::pieces(200, length, move |piece| {
        if name == "head" || (name == "fail" && made != 0) { return Err(std::io::ErrorKind::Other.into()); }
        if name == "none" && made != 0 { return Ok(true); }
        let end = match name.as_str() { "less" => size - 1, "more" => size + 1, _ => size };
        let next = end.min(made + PIECE);
        piece.extend((made..next).map(|index| (index % 251) as u8));
        made = next;
        Ok(made < end)
    });
    if case == "tail" { response.trailers.push(("X-End".to_owned(), b"yes".to_vec())); }
    if case == "body" { response.body.extend_from_slice(b"abc"); }
    response
}

fn reply(request: Request) -> Response {
    let mut parts = request.path().split('/').skip(2);
    let case = parts.next().unwrap_or("");
    let size = parts.next().and_then(|text| text.parse::<usize>().ok()).unwrap_or(0);
    if request.path().starts_with("/pieces/") { return pieces(case, size); }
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
