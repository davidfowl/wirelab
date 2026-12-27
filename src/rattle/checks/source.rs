use http11::{ClientConnection, ClientOptions, ClientRequest, ClientTrailers, ClientUpload};
use std::io::{self, Read};
use std::net::TcpStream;

struct Source {
    size: usize,
    width: usize,
    cursor: usize,
}

fn byte(i: usize) -> u8 { (97 + i) as u8 }

impl Read for Source {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        assert!(!buffer.is_empty());
        let n = (self.size - self.cursor).min(self.width).min(buffer.len());
        for (i, b) in buffer[..n].iter_mut().enumerate() { *b = byte(self.cursor + i); }
        self.cursor += n;
        Ok(n)
    }
}

fn connect(port: &str, limit: usize) -> io::Result<ClientConnection> {
    let authority = format!("127.0.0.1:{port}");
    let peer = TcpStream::connect(&authority)?;
    let options = ClientOptions { max_request_body_bytes: limit, ..ClientOptions::default() };
    ClientConnection::new(peer, &authority, options)
}

fn request(expect: bool) -> ClientRequest<'static> {
    let mut post = ClientRequest::new("POST", "/echo");
    post.expect_continue = expect;
    post
}

pub fn echo(port: &str) -> io::Result<()> {
    let size = 262171;
    let mut client = connect(port, size)?;
    for length in [Some(size), None] {
        for expect in [false, true] {
            let mut source = Source { size, width: 4093, cursor: 0 };
            let mut result = Vec::new();
            let body = ClientUpload { source: &mut source, length, trailers: None };
            let reply = client.upload(&request(expect), body, &mut result)?;
            assert!(client.can_send() && reply.status == 200 && reply.bytes_written == size);
            assert_eq!(source.cursor, size);
            assert_eq!(result.len(), size);
            for (i, b) in result.iter().enumerate() { assert_eq!(*b, byte(i)); }
        }
    }
    let reply = client.send(&ClientRequest::new("GET", "/"))?;
    assert!(reply.status == 200 && reply.body == b"Hello World!");
    println!("Four streamed uploads and downloads of {size} bytes plus successor passed");
    Ok(())
}

// Harness inputs are source properties. Only the HTTP library constructs the wire image.
pub fn observe(args: Vec<String>) -> io::Result<()> {
    assert_eq!(args.len(), 6);
    let length = if args[1] == "-" { None } else { Some(args[1].parse().unwrap()) };
    let mut client = connect(&args[0], args[2].parse().unwrap())?;
    let mut source = Source { size: args[3].parse().unwrap(), width: args[4].parse().unwrap(), cursor: 0 };
    let body = ClientUpload { source: &mut source, length, trailers: None };
    let mut result = Vec::new();
    let reply = client.upload(&request(args[5] == "1"), body, &mut result);
    let status = reply.map(|r| r.status).unwrap_or(0);
    println!("{} {} {} {}", status, source.cursor, client.can_send() as usize, result.len());
    Ok(())
}

// "ab", then a byte now and then until the 100 byte limit.
struct Slow(Source);

impl Read for Slow {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let n = self.0.read(buffer)?;
        if n > 0 { return Ok(n); }
        std::thread::sleep(std::time::Duration::from_millis(50));
        buffer[0] = b'c';
        Ok(1)
    }
}

// tests/library/upload_trailers.py. Fields are name=value, one to a line. "!" fails the callback. "?" keeps the source going.
pub fn trailers(args: Vec<String>) -> io::Result<()> {
    assert_eq!(args.len(), 3);
    let mut client = connect(&args[0], 100)?;
    let names: Vec<&str> = if args[1].is_empty() { Vec::new() } else { args[1].split(',').collect() };
    let mut read = || {
        if args[2] == "!" { return Err(io::ErrorKind::Other.into()); }
        let fields = args[2].split('\n').filter(|line| !line.is_empty());
        Ok(fields.map(|line| line.split_once('=').unwrap()).map(|(name, value)| (name.to_owned(), value.as_bytes().to_vec())).collect())
    };
    let mut result = Vec::new();
    if args[2] == "?" {
        let mut source = Slow(Source { size: 2, width: 8, cursor: 0 });
        let body = ClientUpload { source: &mut source, length: None, trailers: Some(ClientTrailers { names: &names, read: &mut read }) };
        let status = client.upload(&request(false), body, &mut result).map(|r| r.status).unwrap_or(0);
        println!("{status} {} {}", client.can_send() as usize, String::from_utf8_lossy(&result));
        return Ok(());
    }
    // Without chunks there is no place for a trailer. The connection stays usable.
    for length in [Some(2), None] {
        let mut source = Source { size: 2, width: 8, cursor: 0 };
        let body = ClientUpload { source: &mut source, length, trailers: Some(ClientTrailers { names: &names, read: &mut read }) };
        let status = client.upload(&request(false), body, &mut result).map(|r| r.status).unwrap_or(0);
        if length.is_some() {
            assert!(status == 0 && source.cursor == 0 && client.can_send());
            continue;
        }
        let next = if client.can_send() { client.send(&ClientRequest::new("GET", "/next"))?.status } else { 0 };
        println!("{status} {next} {}", String::from_utf8_lossy(&result));
    }
    Ok(())
}

fn text(fields: &[(String, Vec<u8>)]) -> String {
    fields.iter().map(|(name, value)| format!("{name}={}", String::from_utf8_lossy(value))).collect::<Vec<_>>().join(";")
}

// tests/library/interim.py. Print each interim reply as it arrives, and fail at the numbered one.
pub fn interim(args: Vec<String>) -> io::Result<()> {
    assert_eq!(args.len(), 3);
    let mut client = connect(&args[0], 100)?;
    let left = std::cell::Cell::new(args[2].parse::<i64>().unwrap());
    let report = |index: usize, status: usize, fields: &[(String, Vec<u8>)]| {
        println!("interim {index} {status} {}", text(fields));
        left.set(left.get() - 1);
        if left.get() == 0 { Err(io::Error::other("told to fail")) } else { Ok(()) }
    };
    let first = |status: usize, fields: Vec<(String, Vec<u8>)>| report(0, status, &fields);
    let second = |status: usize, fields: Vec<(String, Vec<u8>)>| report(1, status, &fields);
    let result = if args[1] == "pipeline" {
        let (mut head, mut get) = (ClientRequest::new("HEAD", "/1"), ClientRequest::new("GET", "/2"));
        head.interim = Some(&first);
        get.interim = Some(&second);
        client.pipeline(&[head, get], |reply| { println!("final {} {}", reply.status, text(&reply.headers)); Ok(()) })
    } else {
        let mut request = ClientRequest::new(if args[1] == "get" { "GET" } else { "POST" }, "/1");
        request.interim = Some(&first);
        request.expect_continue = args[1] == "expect";
        let mut source = Source { size: 2, width: 8, cursor: 0 };
        let reply = if args[1] == "get" { client.download(&request, &mut Vec::new()) } else {
            client.upload(&request, ClientUpload { source: &mut source, length: None, trailers: None }, &mut Vec::new())
        };
        reply.map(|reply| println!("final {} {}", reply.status, text(&reply.headers)))
    };
    // The caller gets its own error back.
    if left.get() == 0 { assert_eq!(result.unwrap_err().to_string(), "told to fail"); }
    println!("{}", if client.can_send() { "ready" } else { "closed" });
    Ok(())
}
