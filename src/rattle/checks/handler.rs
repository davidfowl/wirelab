use http11::{Request, Response, Server, ServerOptions};

fn handle(request: Request) -> Response {
    let mut response = Response::new(200, Vec::new());
    let (name, value) = match request.path() {
        path if path.starts_with("/tails/") => {
            response.status = path[7..].parse().unwrap_or(0);
            for (name, value) in &request.headers {
                let v = std::str::from_utf8(value).unwrap_or("");
                let n = v.parse::<usize>().unwrap_or(0);
                match name.as_str() {
                    "x-body" if n <= 65536 => response.body = vec![b'b'; n],
                    "x-headers" if n <= 101 => {
                        for _ in 0..n { response.headers.push(("X-Pad".to_owned(), b"x".to_vec())); }
                    }
                    "x-tails" if n <= 101 => {
                        for _ in 0..n { response.trailers.push(("X-Pad".to_owned(), b"x".to_vec())); }
                    }
                    "x-width" if n <= 8193 => response.trailers.push(("X-Pad".to_owned(), vec![b'x'; n])),
                    "x-long" if n <= 8193 => response.trailers.push((format!("X-{}", "n".repeat(n)), Vec::new())),
                    "x-char" if n <= 255 => {
                        let key = format!("X-A{}B", char::from(n as u8));
                        response.trailers.push((key, b"end".to_vec()));
                    }
                    "x-invalid" => response.trailers.push(("X-Note".to_owned(), b"a\r\nb".to_vec())),
                    "x-field" => response.trailers.push((v.to_owned(), b"end".to_vec())),
                    _ => {}
                }
            }
            return response;
        }
        path if path.starts_with("/name/") => (&path[6..], "x"),
        path if path.starts_with("/pair/") && path.len() == 15 => {
            let n = path[6..10].parse::<usize>().unwrap_or(0).min(8193);
            let v = path[11..].parse::<usize>().unwrap_or(0).min(8193);
            response.headers.push(("N".repeat(n), vec![b'v'; v]));
            return response;
        }
        path if path.starts_with("/budget/") => {
            response.status = path[8..].parse().unwrap_or(0);
            if response.status == 200 { response.body.extend_from_slice(b"0123456789"); }
            for (name, value) in &request.headers {
                let n = std::str::from_utf8(value).ok().and_then(|s| s.parse::<usize>().ok()).unwrap_or(0);
                match name.as_str() {
                    "x-count" if n <= 101 => {
                        for _ in 0..n { response.headers.push(("X-Pad".to_owned(), vec![b'x'])); }
                    }
                    "x-pad" if n <= 8193 => response.headers.push(("X-Pad".to_owned(), vec![b'x'; n])),
                    _ => {}
                }
            }
            return response;
        }
        "/length" => ("CoNtEnT-LeNgTh", "3"),
        "/coding" => ("Transfer-Encoding", "chunked"),
        "/newline" => ("X-Test", "a\r\nb"),
        "/reset" => return Response::new(205, Vec::new()),
        "/ok" => {
            response.body = request.body;
            ("X-Test", "yes")
        }
        path => {
            let empty = path.starts_with("/empty/");
            let number = if empty { &path[7..] } else { &path[1..] };
            response.status = number.parse().unwrap_or(0);
            if !empty { response.body.extend_from_slice(b"abc"); }
            ("X-Test", "planned")
        }
    };
    response.headers.push((name.to_owned(), value.as_bytes().to_vec()));
    response
}

fn main() -> std::io::Result<()> {
    let port = std::env::args().nth(1).unwrap();
    let options = ServerOptions { max_requests: 2, max_body_bytes: 3, max_buffered_body_bytes: 4, ..ServerOptions::default() };
    Server::bind(&format!("127.0.0.1:{port}"), options)?.serve(handle)
}
