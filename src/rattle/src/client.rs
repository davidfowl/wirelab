use crate::message;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpStream;
use std::time::Duration;

pub fn probe(port: &str) -> Option<()> {
    if port != "18090" && port != "18091" && port != "18092" {
        return None;
    }
    let addr = format!("127.0.0.1:{}", port);
    let socket = TcpStream::connect(addr.as_str()).ok()?;
    socket
        .set_read_timeout(Some(Duration::from_secs(10)))
        .ok()?;
    socket
        .set_write_timeout(Some(Duration::from_secs(10)))
        .ok()?;
    let mut stream = BufReader::new(socket);
    let payload = b"\x00\xff\r\n\x80";
    let head = format!(
        "POST /echo HTTP/1.1\r\nHost: {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        addr,
        payload.len()
    );
    stream.get_mut().write_all(head.as_bytes()).ok()?;
    stream.get_mut().write_all(payload).ok()?;
    let mut start = Vec::new();
    for _ in 0..16 {
        if !message::line(&mut stream, &mut start, message::LINE_WIRE)? {
            return None;
        }
        let response = message::read_head(&mut stream, &start, Some("POST"))?;
        if response.status < 200 && response.status != 101 {
            continue;
        }
        if response.status != 200 {
            return None;
        }
        if message::read_body(&mut stream, &response)?.as_slice() != payload {
            return None;
        }
        return Some(());
    }
    None
}

struct Prompt<W>(W);
impl<W: Write> Write for Prompt<W> {
    fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
        let count = self.0.write(bytes)?;
        self.0.flush()?;
        Ok(count)
    }
    fn flush(&mut self) -> std::io::Result<()> {
        self.0.flush()
    }
}

pub enum Fields { None, Headers, Both }

pub fn exchange(methods: &[String], download: bool, mut pipeline: bool, fields: Fields) -> Option<()> {
    if methods.iter().any(|m| m != "HEAD" && m != "GET") { return None; }
    let allow_retry = pipeline;
    let mut previous_end = 0;
    let mut issued = 0;
    let mut connection: Option<BufReader<TcpStream>> = None;
    let mut output = std::io::stdout();
    let mut idx = 0;
    while idx < methods.len() {
        let method = &methods[idx];
        if method != "GET" && method != "HEAD" {
            return None;
        }
        if connection.is_none() {
            let socket = TcpStream::connect("127.0.0.1:18093").ok()?;
            socket
                .set_read_timeout(Some(Duration::from_secs(10)))
                .ok()?;
            socket
                .set_write_timeout(Some(Duration::from_secs(10)))
                .ok()?;
            connection = Some(BufReader::new(socket));
        }
        let stream = connection.as_mut()?;
        if issued == idx {
            let count = (methods.len()-idx).min(if pipeline { 16 } else { 1 });
            let mut header = String::new();
            for j in idx..idx+count {
                header.push_str(&format!("{} /{} HTTP/1.1\r\nHost: 127.0.0.1:18093\r\n\r\n",methods[j],j+1));
            }
            stream.get_mut().write_all(header.as_bytes()).ok()?;
            issued += count;
        }
        // Only a clean EOF at the beginning of an unanswered request
        // qualifies. The response loop never retries a partial reply.
        if allow_retry && stream.fill_buf().ok()?.is_empty() {
            if idx < previous_end { return None; }
            previous_end = previous_end.max(issued);
            issued = idx;
            pipeline = false;
            connection = None;
            continue;
        }
        let mut close = false;
        let mut start = Vec::new();
        let mut interim = 0;
        let response = loop {
            if !message::line(stream, &mut start, message::LINE_WIRE)? {
                return None;
            }
            let h = message::read_head(stream, &start, Some(method.as_str()))?;
            close |= h.close;
            if h.status == 101 {
                return None;
            }
            // A 103 leaves the same request outstanding (RFC 9112 §9.2). Retiring
            // HEAD early also preserved our old queue invariant, but made the next
            // 200 look like a GET response. See evidence/OUTSTANDING.md.
            if h.status >= 200 {
                break h;
            }
            interim += 1;
            if interim > 16 {
                return None;
            }
        };
        if download {
            if response.status != 200 { return None; }
            return message::pump(stream, &response, &mut Prompt(output)).map(|_| ());
        }
        let (data, trailers) = message::read_sections(stream, &response)?;
        // RFC 9110 §5.3. Keep occurrence order and withhold the entire
        // result until the final response has passed its body checks.
        if !matches!(fields, Fields::None) {
            output.write_all(&message::field_block(&response.fields, false)).ok()?;
        }
        // RFC 9110 §6.5.1. A same-name trailer stays in its own section.
        if matches!(fields, Fields::Both) {
            output.write_all(&message::field_block(&trailers, false)).ok()?;
        }
        let record = format!("{} {}\n", response.status, data.len());
        output.write_all(record.as_bytes()).ok()?;
        output.write_all(&data).ok()?;
        if close {
            previous_end = previous_end.max(issued);
            issued = idx+1;
            pipeline = false;
            connection = None;
        } else if issued == idx+1 && !stream.buffer().is_empty() {
            connection = None;
        }
        idx += 1;
    }
    Some(())
}

fn send_source<R: std::io::Read, W: Write>(source: &mut R, out: &mut W, block: &mut [u8], mut n: usize, trace: bool) -> Option<()> {
    let mut left = 16 * 1024 * 1024usize;
    loop {
        left = left.checked_sub(n)?;
        write!(out, "{:x}\r\n", n).ok()?;
        out.write_all(&block[..n]).ok()?;
        if n == 0 && trace { out.write_all(b"X-Trace: client\r\nX-Trace: done\r\n").ok()?; }
        out.write_all(b"\r\n").ok()?;
        out.flush().ok()?;
        if n == 0 { return Some(()); }
        n = source.read(block).ok()?;
    }
}

pub fn upload(port: &str, trace: bool) -> Option<()> {
    if !matches!(port, "18090" | "18091" | "18092" | "18093" | "18094" | "18095") { return None; }
    let addr = format!("127.0.0.1:{}", port);
    let socket = TcpStream::connect(addr.as_str()).ok()?;
    socket.set_nodelay(true).ok()?;
    socket.set_read_timeout(Some(Duration::from_secs(10))).ok()?;
    socket.set_write_timeout(Some(Duration::from_secs(10))).ok()?;
    let mut stream = BufReader::new(socket);
    let mut input = std::io::stdin();
    let mut block = [0u8; 8192];
    let first = std::io::Read::read(&mut input, &mut block).ok()?;
    let mut sent = first == 0;
    let framing = if sent { "Content-Length: 0" } else { "Expect: 100-continue\r\nTransfer-Encoding: chunked" };
    let head = if trace {
        let framing = if sent { "Transfer-Encoding: chunked" } else { framing };
        format!("POST /trailers HTTP/1.1\r\nHost: {}\r\n{}\r\nTrailer: X-Trace\r\nTE: trailers\r\nConnection: TE, close\r\n\r\n",addr,framing)
    } else { format!("POST /echo HTTP/1.1\r\nHost: {}\r\n{}\r\nConnection: close\r\n\r\n",addr,framing) };
    stream.get_mut().write_all(head.as_bytes()).ok()?;
    if trace && sent { send_source(&mut input, stream.get_mut(), &mut block, 0, true)?; }
    let mut writer=None;
    let mut start=Vec::new();
    let result=(|| {
        for i in 0..=crate::gate::MAX_INTERIM {
            if !message::line(&mut stream,&mut start,message::LINE_WIRE)? { return None; }
            let h=message::read_head(&mut stream,&start,Some("POST"))?;
            if h.status==101 { return None; }
            let action=crate::gate::step(sent,h.status,i);
            if action==1 {
                let mut out=stream.get_ref().try_clone().ok()?;
                let mut first_block=block;
                writer=Some(std::thread::spawn(move || {
                    let done=send_source(&mut std::io::stdin(),&mut out,&mut first_block,first,trace);
                    if done.is_none() { let _=out.shutdown(std::net::Shutdown::Both); }
                    done
                }));
                sent=true;
            }
            if action==2 {
                if !sent || h.status!=200 { return None; }
                let mut body=Vec::new();
                let trailers=message::pump(&mut stream,&h,&mut body)?;
                if let Some(task)=writer.take() { task.join().ok()??; }
                let mut out=std::io::stdout();
                if trace { writeln!(out,"{}",body.len()).ok()?; }
                out.write_all(&body).ok()?;
                if trace { out.write_all(&message::field_block(&trailers,false)).ok()?; }
                return Some(());
            }
        }
        None
    })();
    if result.is_none() {
        // This one-shot CLI exits on refusal. Do not join a thread that
        // could be blocked in a read from an idle stdin pipe.
        let _=stream.get_ref().shutdown(std::net::Shutdown::Both);
    }
    result
}

pub fn get_range(port: &str, start: &str, stop: &str) -> Option<()> {
    use crate::ranges::{offset,validate};
    if !matches!(port,"18090"|"18091"|"18092"|"18093"|"18094"|"18095") { return None; }
    let a=offset(start.as_bytes())?;
    let b=offset(stop.as_bytes())?;
    if a>b || b>16*1024*1024 { return None; }
    let socket=TcpStream::connect(format!("127.0.0.1:{port}")).ok()?;
    socket.set_read_timeout(Some(Duration::from_secs(10))).ok()?;
    socket.set_write_timeout(Some(Duration::from_secs(10))).ok()?;
    let mut stream=BufReader::new(socket);
    write!(stream.get_mut(),"GET /health HTTP/1.1\r\nHost: localhost:{port}\r\nRange: bytes={a}-{b}\r\nConnection: close\r\n\r\n").ok()?;
    for _ in 0..17 {
        let mut line=Vec::new();
        if !message::line(&mut stream,&mut line,message::LINE_WIRE)? { return None; }
        let h=message::read_head(&mut stream,&line,Some("GET"))?;
        if h.status==101 { return None; }
        if h.status<200 { continue; }
        if !matches!(h.status,200|206|416) { return None; }
        let data=message::read_body(&mut stream,&h)?;
        let interval=validate(h.status,&h.fields,a,b,data.len())?;
        let mut out=std::io::stdout().lock();
        writeln!(out,"{} {}{}",h.status,data.len(),interval).ok()?;
        return out.write_all(&data).ok();
    }
    None
}

pub fn request_once(args: &[String]) -> Option<()> {
    use std::io::Read;
    if args.len()<4 || args.len()>200 || args.len()%2!=0 { return None; }
    let port=args[1].parse::<u16>().ok()?;
    if port==0 || args[1]!=port.to_string() { return None; }
    let method=args[2].as_str();
    let target=args[3].as_str();
    if matches!(method,""|"CONNECT"|"TRACE") || !method.bytes().all(message::token) { return None; }
    if !target.starts_with('/') && target!="*" { return None; }
    let host=format!("127.0.0.1:{}",port);
    crate::target::resolve(method,target,&host)?;
    let mut head=format!("{} {} HTTP/1.1",method,target);
    if head.len()>8192 { return None; }
    head.push_str(&format!("\r\nHost: {}\r\nConnection: close\r\n",host));
    for pair in args[4..].chunks_exact(2) {
        let name=&pair[0];
        let value=&pair[1];
        if name.is_empty() || !name.bytes().all(message::token) || name.len()+2+value.len()>8192 { return None; }
        if matches!(name.to_ascii_lowercase().as_str(),"host"|"connection"|"content-length"|
            "transfer-encoding"|"te"|"trailer"|"upgrade"|"expect"|"keep-alive"|"proxy-connection") {
            return None;
        }
        if value.bytes().any(|c| c!=9 && !(32..=126).contains(&c)) { return None; }
        head.push_str(&format!("{}: {}\r\n",name,value));
        if head.len()>65534 { return None; }
    }
    let mut body=Vec::new();
    let limit=if matches!(method,"GET"|"HEAD"|"OPTIONS"|"DELETE") { 0 } else { 16777216 };
    std::io::stdin().take(limit+1).read_to_end(&mut body).ok()?;
    if body.len()>limit as usize { return None; }
    let length=!body.is_empty() || matches!(method,"POST"|"PUT"|"PATCH");
    let extra=(args.len()-4)/2;
    #[cfg(feature = "contracts")]
    let fits=framing::request_fields(extra,length)==1;
    #[cfg(not(feature = "contracts"))]
    let fits=extra<=98 && (!length || extra<98);
    if !fits { return None; }
    if length {
        head.push_str(&format!("Content-Length: {}\r\n",body.len()));
    }
    head.push_str("\r\n");
    if head.len()>65536 { return None; }
    let mut socket=TcpStream::connect(host.as_str()).ok()?;
    socket.set_read_timeout(Some(Duration::from_secs(30))).ok()?;
    socket.set_write_timeout(Some(Duration::from_secs(30))).ok()?;
    socket.write_all(head.as_bytes()).ok()?;
    let mut stream=BufReader::new(socket);
    let sender=if body.is_empty() {
        None
    } else {
        let mut writer=stream.get_ref().try_clone().ok()?;
        Some(std::thread::spawn(move || writer.write_all(&body).is_ok()))
    };
    let result=receive_once(&mut stream,method);
    if result.is_none() {
        let _=stream.get_ref().shutdown(std::net::Shutdown::Write);
    }
    let sent=match sender {
        Some(handle)=>handle.join().ok()?,
        None=>true,
    };
    let (status,data)=result?;
    if !sent && status<400 { return None; }
    let mut output=std::io::stdout();
    output.write_all(format!("{} {}\n",status,data.len()).as_bytes()).ok()?;
    output.write_all(&data).ok()?;
    Some(())
}

fn receive_once(stream: &mut BufReader<TcpStream>,method: &str) -> Option<(usize,Vec<u8>)> {
    let mut start=Vec::new();
    for _ in 0..17 {
        if !message::line(stream,&mut start,message::LINE_WIRE)? { return None; }
        let h=message::read_head(stream,&start,Some(method))?;
        if h.status==101 { return None; }
        if h.status<200 { continue; }
        // The request already specified Connection: close. Stop sending at
        // the error head even if the peer withholds the response content.
        if h.status>=400 {
            let _=stream.get_ref().shutdown(std::net::Shutdown::Write);
        }
        return Some((h.status,message::read_body(stream,&h)?));
    }
    None
}
