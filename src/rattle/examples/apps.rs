//! Two small applications sharing the public HTTP/1.1 streaming listener.
mod apps_board;
mod apps_jobs;

use http11::{Response, Server, ServerOptions};
use std::io;
use std::sync::Arc;

fn empty(status: usize) -> Response { Response::new(status, Vec::new()) }

fn method_not_allowed(allow: &[u8]) -> Response {
    let mut response = empty(405);
    response.headers.push(("Allow".to_owned(), allow.to_vec()));
    response
}

fn main() -> io::Result<()> {
    let port = std::env::args().nth(1).unwrap_or_else(|| "8080".to_owned())
        .parse::<u16>().map_err(|_| io::ErrorKind::InvalidInput)?;
    let options = ServerOptions { workers: 16, max_body_bytes: 1024 * 1024, ..ServerOptions::default() };
    let server = Server::bind(&format!("127.0.0.1:{port}"), options)?;
    let board = apps_board::Board::default();
    let jobs = Arc::new(apps_jobs::Jobs::default());
    server.serve_streaming(|request, input| match request.path() {
        "/jobs" | "/jobs/events" => jobs.handle(&request, input),
        path if path.starts_with("/tasks/") => board.handle(&request, input),
        _ => empty(404),
    })
}
