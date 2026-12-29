#[path="src/upgrade_table.rs"] mod upgrade_table;
#[path="src/literal_table.rs"] mod literal_table;
#[path="src/line_table.rs"] mod line_table;
#[path="src/extension_table.rs"] mod extension_table;
#[path="src/expectations.rs"] mod expectations;
#[path="src/invitation_table.rs"] mod invitation_table;
#[path="src/guard.rs"] mod guard;
#[path="src/codings.rs"] mod codings;
#[path="src/coding_table.rs"] mod coding_table;
#[path="src/target.rs"] mod target;
#[path = "src/extensions.rs"]
mod extensions;
#[path = "src/message.rs"]
mod message;
#[path="src/version_table.rs"]
mod version_table;
#[path = "src/policy.rs"]
mod policy;
use std::io::{BufReader, Cursor, Seek};

#[test]
fn line_storage_across_read_boundaries() {
    let content = b"X-Name: a\tb\xff";
    let input = [content.as_slice(), b"\r\n\r\nNext\r\n"].concat();
    for width in 1..=input.len() {
        let mut reader = BufReader::with_capacity(width, Cursor::new(&input));
        let mut line = Vec::new();
        assert_eq!(message::line(&mut reader, &mut line, content.len() + 2), Some(true));
        assert_eq!(line, content);
        assert_eq!(message::line(&mut reader, &mut line, 2), Some(true));
        assert!(line.is_empty());
        assert_eq!(message::line(&mut reader, &mut line, 6), Some(true));
        assert_eq!(line, b"Next");
        assert_eq!(message::line(&mut reader, &mut line, 6), Some(false));

        // Preserve one byte past the content limit for overlong_status.
        let mut reader = BufReader::with_capacity(width, Cursor::new(&input));
        assert_eq!(message::line(&mut reader, &mut line, content.len() + 1), None);
        assert_eq!(line, content);
    }
}

fn parse(wire: &[u8], method: Option<&str>, cap: usize) -> Option<(Vec<u8>, u64)> {
    let mut reader = BufReader::with_capacity(cap, Cursor::new(wire));
    let mut start = Vec::new();
    if !message::line(&mut reader, &mut start, 8192)? {
        return None;
    }
    let head = message::read_head(&mut reader, &start, method)?;
    let data = message::read_body(&mut reader, &head)?;
    Some((data, reader.stream_position().ok()?))
}

/// What the generated table says of a line, byte by byte.
fn by_table(input: &[u8], limit: usize) -> Option<(&[u8], usize)> {
    let mut after_cr = false;
    let mut length = 0;
    for (at, &b) in input.iter().enumerate() {
        match line_table::step(b, after_cr) {
            1 if length < limit - 2 => length += 1,
            2 => after_cr = true,
            3 => return Some((&input[..length], at + 1)),
            _ => return None,
        }
    }
    None
}

/// The reader looks at eight bytes at once. It must agree with the table for
/// every byte at every place, beside others and wherever a read or the limit cuts.
#[test]
fn eight_bytes_at_once_follow_the_table() {
    for around in [b' ', b'a', 0x7e, 0x80, 0xff] {
        for byte in 0..=255 {
            for (length, place) in [7, 8, 9, 16, 23].into_iter().flat_map(|n| (0..n).map(move |at| (n, at))) {
                let mut input = vec![around; length];
                input[place] = byte;
                input.extend_from_slice(b"\r\nrest\r\n");
                for (limit, width) in [(64, 64), (64, 11), (length + 2, 64), (length + 1, 64)] {
                    let mut reader = BufReader::with_capacity(width, Cursor::new(&input));
                    let mut line = Vec::new();
                    let read = message::line(&mut reader, &mut line, limit);
                    let expected = by_table(&input, limit);
                    let case = format!("byte {byte} at {place} of {length} beside {around}, limit {limit}, reads of {width}");
                    assert_eq!(read.is_some(), expected.is_some(), "{case}");
                    if let Some((content, used)) = expected {
                        assert_eq!((line.as_slice(), reader.stream_position().unwrap()), (content, used as u64), "{case}");
                    }
                }
            }
        }
    }
}

#[test]
fn response_boundaries() {
    for (method, header, body) in [
        ("HEAD", "200 OK\r\nContent-Length: 500", ""),
        ("GET", "103 Early Hints", ""),
        ("GET", "204 No Content", ""),
        ("GET", "304 Not Modified\r\nContent-Length: 5", ""),
        (
            "GET",
            "101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: sample",
            "",
        ),
        ("CONNECT", "200 Connection Established", ""),
        ("GET", "200 OK\r\nContent-Length: 3", "abc"),
        (
            "GET",
            "200 OK\r\nTransfer-Encoding: chunked",
            "3;v=\"x;y\"\r\nabc\r\n0\r\nX-Final: y\r\n\r\n",
        ),
    ] {
        let first = format!("HTTP/1.1 {header}\r\n\r\n{body}");
        let msg = format!("{first}NEXT");
        for cap in 1..=msg.len() {
            let expected = if body.is_empty() {
                vec![]
            } else {
                b"abc".to_vec()
            };
            assert_eq!(
                parse(msg.as_bytes(), Some(method), cap),
                Some((expected, first.len() as u64))
            );
        }
    }
}
#[test]
fn eof_response() {
    let wire = b"HTTP/1.1 200 OK\r\n\r\n\0\xff";
    assert_eq!(
        parse(wire, Some("GET"), 1),
        Some((vec![0, 255], wire.len() as u64))
    );
}
#[test]
fn errors() {
    for input in [
        "GET / HTTP/1.1\r\n\r\n",
        "GET / HTTP/1.2x\r\nHost: localhost\r\n\r\n",
        "POST / HTTP/1.0\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
        "CONNECT x:443 HTTP/1.0\r\n\r\n",
        "POST / HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\n\r\na",
        "POST / HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n2\r\na",
    ] {
        assert_eq!(parse(input.as_bytes(), None, 1), None);
    }
    for raw in [
        "",
        " 1",
        "2;",
        "1;x=",
        "1;x=\"broken",
        "1;q=\0",
        "fg",
    ] {
        assert_eq!(extensions::size(raw.as_bytes()), None);
    }
    // A size too large to count is still a size. The reader answers 413.
    for raw in ["4000000000001", "FFFFFFFFFFFFFFFFF", "4000000000001;x=1"] {
        assert_eq!(extensions::size(raw.as_bytes()), Some(usize::MAX));
    }
    for (raw, size) in [("1000001", (16 << 20) + 1), ("100000000;x=1", 1 << 32), ("4000000000000", 1 << 50)] {
        assert_eq!(extensions::size(raw.as_bytes()), Some(size));
    }
}

#[test]
fn request_target_form_and_authority() {
    for (method, raw, path, route) in [
        ("GET", "http://host:/", "/", "host:"),
        ("GET", "https://[V2.a,b:]:/", "/", "[V2.a,b:]:"),
        ("OPTIONS", "*", "*", "local"),
        ("GET", "/a%2Fb?q=%23", "/a%2Fb?q=%23", "local"),
        ("GET", "HTTP://example.test", "/", "example.test"),
        ("GET", "https://[::1]?q", "/?q", "[::1]"),
        ("CONNECT", "[::1]:00443", "[::1]:00443", "[::1]:00443"),
    ] {
        assert_eq!(target::resolve(method, raw, "local"), Some((path.into(),route.into())));
    }
    for (method,raw) in [
        ("GET","*"), ("GET","host:80"), ("CONNECT","host"),
        ("CONNECT","/"), ("CONNECT","host:65536"), ("GET","http:///"),
        ("GET","http://u@host/"), ("GET","/a#b"), ("GET","/%0"),
        ("GET","http://[1234]/"), ("CONNECT","host:"),
    ] {
        assert_eq!(target::resolve(method, raw, "local"), None);
    }
    for bad in ["", "a,b", "foo:bar", "[::1]oops", "1:2:3", "%xx"] {
        assert_eq!(target::resolve("GET","http://x/", bad), None);
    }
}

#[test]
fn reason_octets() {
    for byte in 0..=255u8 {
        let mut line = b"HTTP/1.1 204 ".to_vec();
        line.push(byte);
        let permitted = matches!(byte, 9 | 32 | 33..=126 | 128..=255);
        assert_eq!(message::read_head(&mut Cursor::new(b"\r\n"), &line, Some("GET")).is_some(), permitted);
    }
    assert_eq!(parse(b"HTTP/1.1 204 \r\n\r\nsuffix",Some("GET"),1),Some((vec![],17)));
    assert_eq!(parse(b"HTTP/1.1 204\r\n\r\n",Some("GET"),1),None);
}

#[test]
fn coding_sequences() {
    // spec/FRAMING.md applies the single-line, no-empty-member rule to replies too.
    use policy::Mode;
    for (fields, expected) in [
        ("ChUnKeD", Some((Mode::Chunks, false))),
        (",\tchunked, ", None),
        ("gzip, chunked", Some((Mode::Chunks, true))),
        ("gzip\r\nTransfer-Encoding: chunked", None),
        ("ext;x=\"a,b\\\"c\"; y = token, chunked", Some((Mode::Chunks, true))),
        ("chunked, gzip", Some((Mode::Eof, true))),
        ("gzip", Some((Mode::Eof, true))),
        ("chunked, chunked", None),
        ("chunked\r\nTransfer-Encoding: chunked", None),
        ("gzip;foo, chunked", None),
        ("gzip;x=\"open, chunked", None),
        ("chunked;x=1", None),
        (",,,,,,,,,,,,,,,,,chunked", None),
        ("", None),
    ] {
        let raw = format!("Transfer-Encoding: {}\r\n\r\n", fields);
        for cap in 1..=raw.len() {
            let mut input = BufReader::with_capacity(cap,Cursor::new(raw.as_bytes()));
            let h = message::read_head(&mut input,b"HTTP/1.1 200 OK",Some("GET"));
            assert!(h.map(|h| (h.mode,h.unsupported)) == expected, "{}", fields);
        }
    }
}

#[test]
fn decimal_boundary() {
    // A request may state its length once. Leading zeros do not change it.
    for raw in ["3", "0003"] {
        let head = format!("POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: {}\r\n\r\n",raw);
        let wire = format!("{}abcNEXT",head);
        for cap in 1..=wire.len() {
            assert_eq!(parse(wire.as_bytes(),None,cap),Some((b"abc".to_vec(),(head.len()+3) as u64)));
        }
    }
    for raw in ["", "+3", "-3", "3,", "3,4", "3\r\nContent-Length: 4", "3, 003", "03\r\nContent-Length: 3", "18446744073709551616", "16777217"] {
        let wire = format!("POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: {}\r\n\r\nabcNEXT",raw);
        assert_eq!(parse(wire.as_bytes(),None,1),None);
    }
    let head = b"HTTP/1.1 200 OK\r\nContent-Length: 18446744073709551616\r\n\r\n";
    assert_eq!(parse(head,Some("HEAD"),1),Some((vec![],head.len() as u64)));
}

#[test]
fn bounded_pump_stops_on_sink_failure() {
    use std::io::Write;
    struct Sink { bytes: usize, fail_at: usize }
    impl Write for Sink {
        fn write(&mut self, data: &[u8]) -> std::io::Result<usize> {
            assert!(!data.is_empty() && data.len() <= 8192);
            if self.bytes == self.fail_at {
                return Err(std::io::ErrorKind::BrokenPipe.into());
            }
            let n = data.len().min(self.fail_at-self.bytes).min(257);
            self.bytes += n;
            Ok(n)
        }
        fn flush(&mut self) -> std::io::Result<()> { Ok(()) }
    }
    let fields = b"Host: local.test\r\nContent-Length: 16385\r\n\r\n";
    let h = message::read_head(&mut Cursor::new(fields), b"POST /stream HTTP/1.1", None).unwrap();
    for limit in [0, 100, 8192, 13000, 16385] {
        let mut sink = Sink { bytes: 0, fail_at: limit };
        let mut r = Cursor::new(vec![42u8; 17000]);
        let ok = message::pump(&mut r,&h,&mut sink).is_some();
        assert_eq!(ok,limit==16385);
        assert_eq!(sink.bytes,limit);
        assert_eq!(r.position(), if ok {16385} else {(limit/8192*8192) as u64});
    }
}

#[test]
fn ordinary_authority_has_one_view() {
    let raw=b"GET http://a.test:80/authority HTTP/1.1\r\nHost: b.test\r\nX-Original: b.test\r\n\r\nNEXT";
    for cap in 1..=raw.len() {
        let mut r=BufReader::with_capacity(cap,Cursor::new(raw));
        let mut line=Vec::new();
        assert_eq!(message::line(&mut r,&mut line,8192),Some(true));
        let h=message::read_head(&mut r,&line,None).unwrap();
        assert_eq!(h.authority,"a.test:80");
        assert_eq!(h.fields,vec![("host".to_string(),b"a.test:80".to_vec()),
                                 ("x-original".to_string(),b"b.test".to_vec())]);
        assert_eq!(r.stream_position().unwrap(),raw.len() as u64 - 4);
    }
}

#[path = "src/http_date.rs"] mod http_date;
#[path = "src/date.rs"]
mod date;

#[test]
fn every_gregorian_day() {
    // Independent forward enumeration with explicit Gregorian leap rule.
    let mut days = 0;
    for y in 1970..10000 {
        let leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
        let lengths = [31, if leap {29} else {28},31,30,31,30,31,31,30,31,30,31];
        for (m, &last) in lengths.iter().enumerate() {
            for d in 1..=last {
                assert_eq!(date::calendar(days), Some((y,m,d)));
                let imf = date::imf(days * 86400 + 45296).unwrap();
                let expected = (y * 10000 + (m as u64 + 1) * 100 + d) * 1000000 + 123456;
                assert_eq!(http_date::parse(imf.as_bytes(), || panic!("IMF read the clock")), Some(expected));
                days += 1;
            }
        }
    }
    assert_eq!(days, 2932897);
    assert_eq!(date::calendar(days), None);
    assert_eq!(date::imf(u64::MAX), None);
}

#[test]
fn imf_fixed_width() {
    for (second, expected) in [
        (0, "Thu, 01 Jan 1970 00:00:00 GMT"),
        (784111777, "Sun, 06 Nov 1994 08:49:37 GMT"),
        (951782400, "Tue, 29 Feb 2000 00:00:00 GMT"),
        (2147483648, "Tue, 19 Jan 2038 03:14:08 GMT"),
        (4107542400, "Mon, 01 Mar 2100 00:00:00 GMT"),
        (253402300799, "Fri, 31 Dec 9999 23:59:59 GMT"),
    ] {
        assert_eq!(date::imf(second).as_deref(), Some(expected));
    }
    assert_eq!(date::imf(253402300800), None);
}

#[test]
fn imf_every_second_of_a_week() {
    // Thursday 1 January 1970 and the six days after it.
    let names = ["Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"];
    let mut second = 0;
    for (day, name) in names.iter().enumerate() {
        for h in 0..24 { for m in 0..60 { for s in 0..60 {
            let expected = format!("{name}, {:02} Jan 1970 {h:02}:{m:02}:{s:02} GMT", day + 1);
            assert_eq!(date::imf(second), Some(expected));
            second += 1;
        }}}
    }
}

#[test]
fn a_reply_starts_with_its_status_and_the_date_now() {
    let now = || std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_secs();
    for status in ["200 OK", "404 ", "400 Bad Request"] {
        let before = now();
        let line = date::start(status).unwrap();
        assert!((before..=now()).any(|t| line == format!("HTTP/1.1 {status}\r\nDate: {}\r\n", date::imf(t).unwrap())), "{line}");
    }
}

#[path="src/gate.rs"] mod gate;

#[test]
fn upload_action_across_status_and_credit() {
    assert_eq!(gate::MAX_INTERIM,16);
    for before in 0..=17 {
        for sent in [false,true] {
            for status in 100..=599 {
                let expected = match (before,status,sent) {
                    (0..=15,100,false) => 1,
                    (0..=15,100,true) | (0..=15,102..=199,_) => 0,
                    _ => 2,
                };
                assert_eq!(gate::step(sent,status,before),expected,"{before} {status} {sent}");
            }
        }
    }
}
