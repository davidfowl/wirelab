use http11::{Request, Response, Server, ServerOptions};

fn handle(request: Request) -> Response {
    let mut response = Response::new(200, Vec::new());
    let (name, value) = match request.path() {
        "/length" => ("CoNtEnT-LeNgTh", "3"),
        "/coding" => ("Transfer-Encoding", "chunked"),
        "/newline" => ("X-Test", "a\r\nb"),
        "/reset" => return Response::new(205, Vec::new()),
        "/ok" => {
            response.body = request.body;
            ("X-Test", "yes")
        }
        path => return Response::new(path[1..].parse().unwrap(), vec![1]),
    };
    response.headers.push((name.to_owned(), value.as_bytes().to_vec()));
    response
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap();
    let options = ServerOptions { max_requests: 2, max_body_bytes: 3, ..ServerOptions::default() };
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(handle)
}
