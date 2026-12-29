#[cfg(feature = "contracts")]
use reset as reset_content;
#[cfg(not(feature = "contracts"))]
mod reset_content {
    pub fn publish(status: usize, size: usize) -> u8 {
        if status == 205 && size > 0 { 0 } else { 1 }
    }
}
use crate::policy::{self, Length, Mode, Role};
use std::io::BufRead;

/// Content in memory, and the content of any request to a server.
pub const MAX_BODY: usize = 16 * 1024 * 1024;
/// The largest length the parsers read, 1 PiB. Only streams of a client go past MAX_BODY (#411).
pub const MAX_STREAM: usize = 1 << 50;
pub const MAX_FIELDS: usize = 100;
pub(super) const CHUNK_OVERHEAD: usize = 1024 * 1024;

pub struct Head {
    pub method: String,
    pub target: String,
    pub authority: String,
    pub status: usize,
    pub mode: Mode,
    pub size: usize,
    pub close: bool,
    /// The request came from an HTTP/1.0 client. It gets no interim reply,
    /// no chunked reply and no reuse (RFC 9112 Appendix C, #106).
    pub legacy: bool,
    pub expect: bool,
    pub refused_expectation: bool,
    pub willing: bool,
    pub protocols: usize,
    pub unsupported: bool,
    pub too_large: bool,
    /// The target names an https resource, which this listener cannot serve.
    pub misdirected: bool,
    pub fields: Vec<(String, Vec<u8>)>,
}

// Line content limit excludes CRLF. Section budgets include every delimiter.
pub const LINE_WIRE: usize = 8192 + 2;
pub const SECTION: usize = 64 * 1024;

// RFC 9112 §2.2 permits bare LF in heads. Kestrel tests both modes. We
// require CRLF everywhere so field boundaries agree with the strict chunk
// reader (§7.1). See CVE-2022-35256 and CVE-2025-22871 in evidence/LINES.md.
pub fn line<R: BufRead>(reader: &mut R, out: &mut Vec<u8>, limit: usize) -> Option<bool> {
    Some(!matches!(scan_line(reader, out, limit, None)?, Line::Eof))
}

enum Line { Eof, Empty, Content }

// How many bytes at the start of a line's rest are surely text, found eight at a
// time. The line table takes every byte from 32 on but DEL. It decides on the
// others, and on the last few bytes of a block.
fn text(bytes: &[u8]) -> usize {
    const ONES: u64 = u64::MAX / 255;
    const HIGH: u64 = ONES << 7;
    let mut at = 0;
    while let Some(&eight) = bytes[at..].first_chunk::<8>() {
        let word = u64::from_le_bytes(eight);
        let del = word ^ (ONES * 0x7f);
        // A borrow can only reach bytes above the first one found.
        let stop = ((word.wrapping_sub(ONES * 32) & !word) | (del.wrapping_sub(ONES) & !del)) & HIGH;
        if stop != 0 { return at + stop.trailing_zeros() as usize / 8; }
        at += 8;
    }
    at
}

// A contiguous field can be processed before consume invalidates the input.
// Split fields and callers of line() still own the bytes in out.
fn scan_line<R: BufRead>(reader: &mut R, out: &mut Vec<u8>, limit: usize,
                         visit: Option<&mut dyn FnMut(&[u8]) -> Option<()>>) -> Option<Line> {
    out.clear();
    let cap = limit.min(LINE_WIRE).checked_sub(2)?;
    let mut after_cr = false;
    loop {
        let block = reader.fill_buf().ok()?;
        if block.is_empty() {
            return if out.is_empty() && !after_cr { Some(Line::Eof) } else { None };
        }
        let mut used = 0;
        // Validate the contiguous prefix before copying it once. The CR and
        // LF consume input but never occupy space in the application line.
        let mut data = 0;
        let room = cap - out.len();
        let mut complete = false;
        while used < block.len() {
            if !after_cr {
                let plain = text(&block[used..]).min(room - data);
                used += plain;
                data += plain;
                if used == block.len() { break; }
            }
            let b = block[used];
            used += 1;
            match crate::line_table::step(b, after_cr) {
                1 if data < room => data += 1,
                // One byte past the limit marks a line that failed only for
                // its length. See overlong_status.
                1 => { out.extend_from_slice(&block[..used]); return None; }
                2 => after_cr = true,
                3 => { complete = true; break; }
                _ => { out.extend_from_slice(&block[..data]); return None; }
            }
        }
        if !complete {
            out.extend_from_slice(&block[..data]);
            reader.consume(used);
            continue;
        }
        let bytes = if visit.is_some() && out.is_empty() {
            &block[..data]
        } else {
            out.extend_from_slice(&block[..data]);
            out.as_slice()
        };
        let kind = if bytes.is_empty() { Line::Empty } else { Line::Content };
        let status = match visit { Some(check) => check(bytes), None => Some(()) };
        reader.consume(used);
        status?;
        return Some(kind);
    }
}

// RFC 9112 §3, spec/START-LINES.md. What a request line over the limit gets,
// from the bytes before the limit. 414 when a method and a space came first,
// 501 when the method itself never ended, 400 when the line was already
// malformed. nginx and Kestrel send 414 for an over-long target too (#133).
pub fn overlong_status(line: &[u8]) -> &'static str {
    const BAD: &str = "400 Bad Request";
    if line.len() != LINE_WIRE - 1 { return BAD; }
    let line = &line[..LINE_WIRE - 2];
    let Some(end) = line.iter().position(|&c| !token(c)) else { return "501 Not Implemented"; };
    if end == 0 || line[end] != b' ' { return BAD; }
    let mut target = &line[end + 1..];
    // The limit can fall inside the version of a line that is just too long.
    if let Some(end) = target.iter().position(|&c| c == b' ') {
        if !b"HTTP/1.".starts_with(&target[end + 1..]) { return BAD; }
        target = &target[..end];
    }
    if target.is_empty() || target.iter().any(|&c| !(33..=126).contains(&c) || c == b'#') { return BAD; }
    "414 URI Too Long"
}

// RFC 9110 §11.4. A comma in a credentials value may only separate
// name=value parameters. RFC 9110 §5.3 lets anyone on the way join repeated
// lines with a comma, which hides the repeat we refuse, so `Basic a, Basic b`
// is refused here (#130). The rest of the grammar is not enforced: AWS
// Signature Version 4 sends unquoted values the grammar forbids.
fn one_credential(value: &[u8]) -> bool {
    // 0 free, 1 after a comma, 2 in a name, 3 after a name, 4 after '='.
    let mut state = 0;
    let mut quoted = false;
    let mut escaped = false;
    for &c in value {
        if quoted {
            if escaped { escaped = false; }
            else if c == b'\\' { escaped = true; }
            else if c == b'"' { quoted = false; }
            continue;
        }
        let blank = c == b' ' || c == b'\t';
        state = match state {
            1 | 3 | 4 if blank => state,
            1 | 2 if token(c) => 2,
            2 if blank => 3,
            2 | 3 if c == b'=' => 4,
            4 if c == b'=' || c == b',' => return false,
            0 | 4 => {
                if c == b'"' { quoted = true; }
                if c == b',' { 1 } else { 0 }
            }
            _ => return false,
        };
    }
    state == 0 && !quoted
}

pub fn token(c: u8) -> bool { NAME[c as usize] != 0 }

/// RFC 9110 §5.6.2. The lowercase form of each byte that a name may hold, and 0 for the rest.
static NAME: [u8; 256] = {
    let mut table = [0; 256];
    let mut c = 0;
    while c < 256 {
        let b = c as u8;
        table[c] = match b {
            b'A'..=b'Z' => b + 32,
            b'a'..=b'z' | b'0'..=b'9' | b'!' | b'#' | b'$' | b'%' | b'&' | b'\'' | b'*' | b'+'
                | b'-' | b'.' | b'^' | b'_' | b'`' | b'|' | b'~' => b,
            _ => 0,
        };
        c += 1;
    }
    table
};

pub fn trim(mut s: &[u8]) -> &[u8] {
    while !s.is_empty() && (s[0] == 32 || s[0] == 9) {
        s = &s[1..];
    }
    while !s.is_empty() && (s[s.len() - 1] == 32 || s[s.len() - 1] == 9) {
        s = &s[..s.len() - 1];
    }
    s
}

pub fn number(s: &[u8], base: usize) -> Option<usize> {
    if s.is_empty() {
        return None;
    }
    let mut n = 0;
    for &c in s {
        let d = (c as char).to_digit(base as u32)? as usize;
        n = n * base + d;
        if n > MAX_STREAM {
            return None;
        }
    }
    Some(n)
}

/// Initial fields to expose to a projected handler. Build once at startup.
/// The parser still validates and counts every line. Trailers are separate.
pub struct HeaderSelection {
    fallback: HeaderNames,
    paths: Vec<(String, HeaderNames)>,
}

impl HeaderSelection {
    pub fn none() -> Self { Self { fallback: HeaderNames::empty(), paths: Vec::new() } }

    /// Case-insensitive, distinct token names within the field-section limits.
    pub fn new(names: &[&str]) -> std::io::Result<Self> {
        Ok(Self { fallback: HeaderNames::new(names)?, paths: Vec::new() })
    }

    /// Replace the default selection for this exact, case-sensitive path.
    /// Like Request::path(), exclude the query and keep URI escapes encoded.
    /// An empty list opts out of all initial fields on this path.
    pub fn for_path(mut self, path: &str, names: &[&str]) -> std::io::Result<Self> {
        let invalid = || std::io::Error::new(std::io::ErrorKind::InvalidInput, "invalid or duplicate path");
        if path.len() > LINE_WIRE - 2 || path.contains('?') || !crate::target::origin(path) {
            return Err(invalid());
        }
        let index = self.lookup(path).err().ok_or_else(invalid)?;
        self.paths.insert(index, (path.to_owned(), HeaderNames::new(names)?));
        Ok(self)
    }

    fn lookup(&self, path: &str) -> Result<usize, usize> {
        self.paths.binary_search_by(|(key, _)| key.as_str().cmp(path))
    }

    pub(super) fn resolve(&self, target: &str) -> &HeaderNames {
        if self.paths.is_empty() { return &self.fallback; }
        match self.lookup(request_path(target)) {
            Ok(index) => &self.paths[index].1,
            Err(_) => &self.fallback,
        }
    }
}

pub(super) fn request_path(target: &str) -> &str {
    target.split('?').next().unwrap_or("")
}

// A borrowed endpoint selects one key. Only the values live in the request.
// Record excess occurrences without allocating them or changing the parser's
// normal validation and error precedence.
pub(super) enum Slot {
    Empty,
    One(Vec<u8>),
    Excess,
    Many(Vec<Vec<u8>>),
}

impl Slot {
    fn push(&mut self, value: &[u8], repeated: bool) {
        match self {
            Self::Empty if repeated => {
                let mut values = Vec::with_capacity(2);
                values.push(value.to_vec());
                *self = Self::Many(values);
            }
            Self::Empty => *self = Self::One(value.to_vec()),
            Self::Many(values) => values.push(value.to_vec()),
            _ => *self = Self::Excess,
        }
    }
}

pub(super) enum HeaderNames {
    Names(Vec<String>),
    Slot(String, bool),
}

impl HeaderNames {
    pub(super) fn empty() -> Self { Self::Names(Vec::new()) }

    fn canonical(name: &str) -> std::io::Result<String> {
        if name.is_empty() || name.len() > LINE_WIRE - 3 || !name.bytes().all(token) {
            return Err(std::io::Error::new(std::io::ErrorKind::InvalidInput, "invalid header selection"));
        }
        Ok(name.to_ascii_lowercase())
    }

    pub(super) fn new(names: &[&str]) -> std::io::Result<Self> {
        let invalid = || std::io::Error::new(std::io::ErrorKind::InvalidInput, "invalid header selection");
        if names.len() > MAX_FIELDS { return Err(invalid()); }
        let mut budget = SECTION;
        let mut selection = Vec::new();
        for name in names {
            selection.push(Self::canonical(name)?);
            budget = budget.checked_sub(name.len() + 3).ok_or_else(invalid)?;
        }
        selection.sort_unstable();
        if selection.windows(2).any(|pair| pair[0] == pair[1]) { return Err(invalid()); }
        Ok(Self::Names(selection))
    }

    pub(super) fn slot(name: &str, repeated: bool) -> std::io::Result<Self> {
        Ok(Self::Slot(Self::canonical(name)?, repeated))
    }

    pub(super) fn captures(&self, key: &str) -> bool {
        match self {
            Self::Names(names) => names.binary_search_by(|name| name.as_str().cmp(key)).is_ok(),
            Self::Slot(name, _) => name == key,
        }
    }

    pub(super) fn declared(&self, name: &str) -> bool {
        match self {
            Self::Names(names) => names.iter().any(|key| key.eq_ignore_ascii_case(name)),
            Self::Slot(key, _) => key.eq_ignore_ascii_case(name),
        }
    }
}

// `over` reports a section that is well formed but past a limit: more than
// 64 KiB, or more than 100 lines. The servers answer that with 431, as C#
// and Blood do. A single line past 8 KiB stays a 400 (#109).
// `see` judges each field before the next line is read. A client that sent a
// bad line is refused then, not at the end of the section (#230).
fn fields<R: BufRead>(reader: &mut R, mut budget: usize, over: &mut bool,
                      selected: Option<&HeaderNames>, connect: bool, slot: &mut Slot,
                      see: &mut dyn FnMut(&str, &[u8]) -> Option<()>) -> Option<Vec<(String, Vec<u8>)>> {
    let mut result = Vec::new();
    let mut count = 0;
    let mut scratch = Vec::new();
    let mut short = [0u8; 32];
    let mut long = Vec::new();
    let mut accept = |raw: &[u8]| -> Option<()> {
        if raw.len() + 2 > budget {
            *over = true;
            return None;
        }
        budget -= raw.len() + 2;
        if raw.is_empty() {
            return Some(());
        }
        if count >= MAX_FIELDS {
            *over = true;
            return None;
        }
        // One pass finds the colon, checks the name and writes it in lowercase.
        // Never modify the receive window. Reuse one name buffer per
        // section and allocate extra space only for an unusually long name.
        let mut colon = 0;
        long.clear();
        loop {
            let c = *raw.get(colon)?;
            if c == b':' { break; }
            let lower = NAME[c as usize];
            if lower == 0 { return None; }
            if colon < short.len() {
                short[colon] = lower;
            } else {
                if long.is_empty() { long.extend_from_slice(&short); }
                long.push(lower);
            }
            colon += 1;
        }
        if colon == 0 { return None; }
        count += 1;
        let name = if colon <= short.len() { &short[..colon] } else { &long[..] };
        let key = std::str::from_utf8(name).ok()?;
        // The line table has refused control bytes already.
        let value = trim(&raw[colon + 1..]);
        see(key, value)?;
        // Keep protocol inputs until the server checks nominations and
        // CONNECT's raw Host. Selection never changes validation or dispatch.
        let retain = match selected {
            Some(HeaderNames::Slot(name, repeated)) => {
                // Host is supplied below, after authority resolution.
                if name == key && key != "host" { slot.push(value, *repeated); }
                false
            }
            Some(plan) => plan.captures(key),
            None => true,
        };
        if retain || key == "connection" || (connect && key == "host") {
            result.push((key.to_owned(), value.to_vec()));
        }
        Some(())
    };
    loop {
        match scan_line(reader, &mut scratch, LINE_WIRE, Some(&mut accept))? {
            Line::Eof => return None,
            Line::Empty => return Some(result),
            Line::Content => {}
        }
    }
}

fn version_error(v: &[u8]) -> usize {
    if v.len()!=8 || !v.starts_with(b"HTTP/") || v[6]!=b'.'
        || !v[5].is_ascii_digit() || !v[7].is_ascii_digit() { return 400; }
    crate::version_table::step(v[5]-48,v[7]-48)
}

pub fn unsupported_major(line: &[u8]) -> bool {
    let mut parts=line.splitn(3, |&b| b==b' ');
    let method=parts.next().unwrap_or_default();
    let target=parts.next().unwrap_or_default();
    let version=parts.next().unwrap_or_default();
    version_error(version)==505 && !method.is_empty() && method.iter().copied().all(token)
        && !target.is_empty() && target.iter().all(|&b| b.is_ascii_graphic() && b!=b'#')
}

impl Head {
    pub fn nominates(&self, name: &[u8]) -> bool {
        self.fields.iter().any(|(key, value)| key == "connection" &&
            value.split(|&c| c == b',').any(|v| trim(v).eq_ignore_ascii_case(name)))
    }
}

pub fn read_head<R: BufRead>(
    reader: &mut R,
    start: &[u8],
    response_to: Option<&str>,
) -> Option<Head> {
    read_head_with_upgrade(reader, start, response_to, None)
}

// No slash and an empty version are distinct. Only the former is legal.
pub type Protocol<'a> = (&'a [u8], Option<&'a [u8]>);

pub fn protocol(item: &[u8]) -> Option<Protocol<'_>> {
    let mut parts = item.split(|&c| c == b'/');
    let name = parts.next()?;
    let version = parts.next();
    if name.is_empty() || !name.iter().copied().all(token)
        || version.is_some_and(|v| v.is_empty() || !v.iter().copied().all(token))
        || parts.next().is_some() { return None; }
    Some((name, version))
}

pub fn read_head_with_upgrade<R: BufRead>(
    reader: &mut R,
    start: &[u8],
    response_to: Option<&str>,
    supported: Option<Protocol<'_>>,
) -> Option<Head> {
    read_head_reporting(reader, start, response_to, supported, &mut "")
}

/// As read_head_with_upgrade. `refusal` is set when a request with a fault
/// must get another status than 400.
pub fn read_head_reporting<R: BufRead>(
    reader: &mut R,
    start: &[u8],
    response_to: Option<&str>,
    supported: Option<Protocol<'_>>,
    refusal: &mut &'static str,
) -> Option<Head> {
    read_head_capturing(reader, start, response_to, supported, refusal, &mut Slot::Empty, |_, _| None)
}

pub(super) fn read_head_capturing<'a, R: BufRead>(
    reader: &mut R,
    start: &[u8],
    response_to: Option<&str>,
    supported: Option<Protocol<'_>>,
    refusal: &mut &'static str,
    slot: &mut Slot,
    select: impl FnOnce(&str, &str) -> Option<&'a HeaderNames>,
) -> Option<Head> {
    let mut parts = start.splitn(3, |&c| c == b' ');
    let first = std::str::from_utf8(parts.next()?).ok()?;
    let second = std::str::from_utf8(parts.next()?).ok()?;
    let last = parts.next()?;
    let mut status = 0;
    let mut role = Role::Request;
    // Go, nginx and Kestrel serve HTTP/1.0, and so do load testers and health checks.
    // Apache and Tinyproxy still answer CONNECT with it (comparison/forward_proxies).
    let legacy = if response_to.is_none() { last } else { first.as_bytes() } == b"HTTP/1.0";
    if let Some(method) = response_to {
        if (!legacy && version_error(first.as_bytes()) != 0) || second.len() != 3
            || !last.iter().all(|&c| c == 9 || (c >= 32 && c != 127)) {
            return None;
        }
        status = number(second.as_bytes(), 10)?;
        if !(100..=599).contains(&status) {
            return None;
        }
        // RFC 9110 §15.2. HTTP/1.0 has no interim reply and no switch.
        if legacy && status < 200 { return None; }
        // RFC 9110 §15.3.6 forbids content on 205. RFC 9112 §6.3 still
        // requires ordinary framing for GET. Grouping 205 with 204 passes a
        // zero-length check but leaves the last chunk unread (evidence/RESET.md).
        role = if status == 101 || (method == "CONNECT" && status / 100 == 2) {
            Role::Handoff
        } else if method == "HEAD" || status < 200 || status == 204 || status == 304 {
            Role::NoBody
        } else {
            Role::Response
        };
    } else {
        if (!legacy && version_error(last) != 0)
            || (legacy && first == "CONNECT")
            || first.is_empty()
            || !first.bytes().all(token)
            || second.is_empty()
            || !second.bytes().all(|c| c.is_ascii_graphic() && c != b'#')
        {
            return None;
        }
    }
    // The target is known to be good or bad before any field arrives.
    let routed = if response_to.is_none() {
        Some(crate::target::resolve_without_host(first, second)?)
    } else { None };
    // Resolve once per request. Capture and checked lookups borrow the same names.
    let selected = routed.as_ref().and_then(|(target, _)| select(first, target));
    let mut host: Option<String> = None;
    let mut canonical: Option<Vec<u8>> = None;
    let mut preferences = crate::codings::Chain::new();
    let mut coding = crate::codings::Chain::new();
    let mut coded = false;
    let mut close = false;
    let mut empty_options = 0;
    let mut empty_protocols = 0;
    let mut protocols = 0;
    let mut expectations = crate::expectations::Expectations::new();
    let (mut authorization, mut proxy_authorization) = (false, false);
    let mut see = |key: &str, value: &[u8]| -> Option<()> {
        if response_to == Some("CONNECT") && status / 100 == 2 &&
            (key == "content-length" || key == "transfer-encoding") { return Some(()); }
        match key {
            "host" if response_to.is_none() => {
                if host.is_some() {
                    return None;
                }
                let value = std::str::from_utf8(value).ok()?;
                crate::target::authority(value, false)?;
                host = Some(value.to_owned());
            }
            // Two sets of credentials let two readers pick different ones.
            "authorization" | "proxy-authorization" if response_to.is_none() => {
                let seen = if key == "authorization" { &mut authorization } else { &mut proxy_authorization };
                if *seen || !one_credential(value) { return None; }
                *seen = true;
            }
            "content-length" => {
                // RFC 9110 §8.6 lets a recipient accept equal lengths in a
                // list or on two lines. We refuse any repeat, in a request
                // (#104) and in a response (#186). One value has one reader.
                if canonical.is_some() || value.is_empty() || !value.iter().all(u8::is_ascii_digit) { return None; }
                let mut digits = &value[..];
                while digits.len() > 1 && digits[0] == b'0' {
                    digits = &digits[1..];
                }
                // No body this long can be served, whatever follows.
                if response_to.is_none() && number(digits, 10).is_none_or(|n| n > MAX_BODY) {
                    *refusal = "413 Content Too Large";
                    return None;
                }
                canonical = Some(digits.to_vec());
            }
            // RFC 9110 §§7.8, 10.1.1. Ignore TE, Expect and Upgrade from HTTP/1.0.
            "te" if response_to.is_none() && !legacy => preferences.preference(value)?,
            // CVE-2024-1135 (evidence/CODINGS.md). A later field can change which
            // coding is final. Keep one ordered chain across lines (RFC 9110 §5.3),
            // then decide framing before decoder support (RFC 9112 §§6.1, 6.3).
            "transfer-encoding" => {
                // RFC 9112 §6.1. HTTP/1.0 has no transfer codings.
                if legacy { return None; }
                // RFC 9110 §5.6.1 lets a recipient skip empty list elements. Here an
                // empty element is refused. `chunked,` and an extra empty line are
                // known disguises for smuggling. Found by the differential fuzzer (#88).
                if value.split(|&c| c == b',').any(|item| trim(item).is_empty()) {
                    return None;
                }
                // One Transfer-Encoding line only, as in Go and nginx. Codings spread
                // over several lines are a way to show two servers two framings (#88).
                // Both rules hold for a response too (#186).
                if coded { return None; }
                coded = true;
                coding.push(value)?
            }
            "expect" if response_to.is_none() && !legacy => expectations.push(value)?,
            "upgrade" if response_to.is_none() || status == 101 => {
                // RFC 9110 §7.8. Ignore Upgrade from HTTP/1.0.
                if legacy { return Some(()); }
                for item in value.split(|&c| c == b',').map(trim) {
                    if item.is_empty() {
                        // RFC 9110 §§5.3, 5.6.1.2. One allowance across
                        // repeated fields. See spec/HANDOFF.md for the reset control.
                        empty_protocols = crate::upgrade_table::charge(empty_protocols);
                        if empty_protocols == 0 { return None; }
                        continue;
                    }
                    let (name, version) = protocol(item)?;
                    // RFC 9110 §7.8. Validate the syntax even if this host
                    // has no upgrade protocol. Versions are case-sensitive.
                    let hit = supported.is_some_and(|(protocol, expected)| {
                        name.eq_ignore_ascii_case(protocol) && version == expected
                    });
                    protocols = crate::upgrade_table::step(protocols,hit);
                }
            }
            "connection" => {
                for item in value.split(|&c| c == b',').map(trim) {
                    if item.is_empty() {
                        empty_options += 1;
                        if empty_options > 16 { return None; }
                        continue;
                    }
                    if !item.iter().all(|b| token(*b)) { return None; }
                    if item.eq_ignore_ascii_case(b"close") {
                        close = true;
                    }
                }
            }
            _ => {}
        }
        Some(())
    };
    let mut over = false;
    let read = fields(reader, SECTION.checked_sub(start.len()+2)?, &mut over, selected, first == "CONNECT", slot, &mut see);
    // RFC 6585 §5. Too many fields, or too many bytes of them.
    if over { *refusal = "431 Request Header Fields Too Large"; }
    let mut headers = read?;
    // A closing interim response ends here, even if more bytes are buffered.
    if response_to.is_some() && status < 200 && close { return None; }
    // HTTP/1.0 did not require Host. Only a target that names no host leaves
    // the choice to the field (RFC 9112 §3.2.2).
    let (target, mut authority) = routed.unwrap_or_default();
    if response_to.is_none() {
        if host.is_none() && !legacy { return None; }
        if authority.is_empty() { authority = host.clone().unwrap_or_default(); }
    }
    // Keep arbitrarily large syntactically valid metadata distinct from
    // malformed input. Size is never used for allocation when over limit.
    let size = canonical.map(|ds| number(&ds, 10).unwrap_or(MAX_STREAM + 1));
    let length = if size.is_some() {
        Length::Valid
    } else {
        Length::Absent
    };
    let (transfer, unsupported) = coding.finish()?;
    // Sender prohibitions are checked separately from body-length precedence.
    // A successful CONNECT has its own rule to ignore framing fields.
    if response_to.is_some() && !matches!(role, Role::Handoff) {
        let coded = !matches!(transfer, policy::Transfer::Absent);
        if !crate::guard::allows(status, size.is_some(), coded) {
            return None;
        }
    }
    let mode = policy::select(role, transfer, length);
    if mode == Mode::Reject {
        return None;
    }
    // Keep CONNECT's raw Host for the local tunnel eligibility check.
    // Ordinary consumers must see the same origin through either interface.
    if response_to.is_none() && first != "CONNECT" && host.as_deref() != Some(authority.as_str()) {
        for (name, value) in &mut headers {
            if name == "host" {
                *value = authority.as_bytes().to_vec();
            }
        }
    }
    if let Some(HeaderNames::Slot(name, repeated)) = selected {
        if name == "host" && host.is_some() { slot.push(authority.as_bytes(), *repeated); }
    }
    Some(Head {
        // The first response token is a version, never an application method.
        method: if response_to.is_some() { String::new() } else { first.to_string() },
        target,
        authority,
        status,
        mode,
        size: size.unwrap_or(0),
        // RFC 9112 §9.3. We do not offer HTTP/1.0 keep-alive. A tunnel has no next request.
        close: close || mode == Mode::Eof || (legacy && !matches!(role, Role::Handoff)),
        legacy,
        expect: expectations.state == 1,
        refused_expectation: expectations.state == 2,
        too_large: mode == Mode::Fixed && size.unwrap_or(0) > if response_to.is_none() { MAX_BODY } else { MAX_STREAM },
        unsupported: unsupported && matches!(mode, Mode::Eof | Mode::Chunks),
        misdirected: response_to.is_none() && crate::target::misdirected(second),
        willing: preferences.willing,
        protocols,
        fields: headers,
    })
}

// Bounded reads stop exactly at the current fixed body or chunk boundary.
fn forward<R: BufRead, W: std::io::Write>(
    r: &mut R, out: &mut W, mut left: usize
) -> Option<()> {
    while left > 0 {
        let available = r.fill_buf().ok()?;
        let n = left.min(available.len()).min(8192);
        if n == 0 { return None; }
        out.write_all(&available[..n]).ok()?;
        r.consume(n);
        left -= n;
    }
    Some(())
}

pub type Trailers = Vec<(String, Vec<u8>)>;

// Buffered forwarding and the public pull reader share the same metadata
// budget and trailer checks. Call next only after consuming the whole chunk.
pub(super) struct Chunks {
    raw: Vec<u8>,
    overhead: usize,
    remaining: usize,
    pub(super) after_data: bool,
    pub(super) too_large: bool,
    // A server refuses every chunk extension. RFC 9112 §7.1.1 says to
    // ignore those it does not know, and no client we know sends one.
    // Kestrel refuses them by default since its smuggling fix
    // (CVE-2025-55315), and we have no old clients to keep working (#74).
    // Our client still reads them in a response.
    pub(super) plain: bool,
    // The trailer section was past its size or line limit.
    pub(super) over_fields: bool,
    endless: bool,
}

// A client that asked for more than 16 MiB may see any number of chunks. Like
// Go, let each pay for its own framing: 16 bytes and twice its content. What is
// left over is never more than 1 MiB.
pub(super) fn earn(overhead: usize, count: usize) -> usize { CHUNK_OVERHEAD.min(overhead + 16 + 2 * count) }

impl Chunks {
    pub(super) fn new(limit: usize) -> Self {
        Self { raw: Vec::new(), overhead: CHUNK_OVERHEAD, remaining: limit,
               after_data: false, too_large: false, plain: false, over_fields: false,
               endless: limit > MAX_BODY }
    }

    pub(super) fn next<R: BufRead>(&mut self, reader: &mut R) -> Option<usize> {
        // CVE-2025-43859. Even if the data ends in CRLF, RFC 9112 §7.1
        // requires a separate CRLF exactly here. Accept zero line bytes.
        if self.after_data && !line(reader, &mut self.raw, 2)? { return None; }
        if !line(reader, &mut self.raw, LINE_WIRE)? { return None; }
        if self.plain && !self.raw.iter().all(u8::is_ascii_hexdigit) { return None; }
        // RFC 9112 §7.1.1, CVE-2024-22019. Count the size line and both
        // delimiters separately from the decoded byte budget.
        self.overhead = self.overhead.checked_sub(self.raw.len() + 4)?;
        let count = crate::extensions::size(&self.raw)?;
        if count > self.remaining {
            self.too_large = true;
            return None;
        }
        self.remaining -= count;
        if self.endless { self.overhead = earn(self.overhead, count); }
        self.after_data = true;
        Some(count)
    }
}

// A zero chunk starts the trailer section. Its blank line must precede
// reuse even with no fields (RFC 9112 §7.1, CVE-2023-46589).
pub(super) fn read_trailers<R: BufRead>(reader: &mut R, over: &mut bool) -> Option<Trailers> {
    fields(reader, SECTION, over, None, false, &mut Slot::Empty, &mut |name, _| {
        if matches!(name,
            "host" | "content-length" | "transfer-encoding" | "connection"
            | "te" | "trailer" | "upgrade" | "expect" | "authorization"
            | "range" | "if-range" | "if-modified-since" | "if-unmodified-since"
            | "if-match" | "if-none-match" | "proxy-authorization" | "content-type" | "content-encoding"
        ) { return None; }
        Some(())
    })
}

pub fn pump<R: BufRead, W: std::io::Write>(r: &mut R, h: &Head, out: &mut W) -> Option<Trailers> {
    pump_bounded(r, h, out, MAX_BODY)
}

pub fn pump_bounded<R: BufRead, W: std::io::Write>(r: &mut R, h: &Head, out: &mut W, limit: usize) -> Option<Trailers> {
    pump_as(r, h, out, limit, &mut false, false)
}

/// The server's pump. `over` is set when the trailer section was refused
/// only for its number of lines or total size. Chunk extensions are refused.
pub fn pump_reporting<R: BufRead, W: std::io::Write>(r: &mut R, h: &Head, out: &mut W, limit: usize, over: &mut bool) -> Option<Trailers> {
    pump_as(r, h, out, limit, over, true)
}

fn pump_as<R: BufRead, W: std::io::Write>(r: &mut R, h: &Head, out: &mut W, limit: usize, over: &mut bool, server: bool) -> Option<Trailers> {
    if h.unsupported || h.too_large || (h.mode == Mode::Fixed && h.size > limit) { return None; }
    match h.mode {
        Mode::Empty | Mode::Switch => {}
        Mode::Fixed => forward(r, out, h.size)?,
        Mode::Eof => {
            let mut remaining = limit;
            loop {
                let n = r.fill_buf().ok()?.len().min(8192);
                if n == 0 { break; }
                remaining = remaining.checked_sub(n)?;
                forward(r, out, n)?;
            }
        }
        Mode::Chunks => {
            let mut chunks = Chunks::new(limit);
            chunks.plain = server;
            loop {
                let count = chunks.next(r)?;
                if count == 0 { return read_trailers(r, over); }
                forward(r, out, count)?;
            }
        }
        Mode::Reject => return None,
    }
    Some(Vec::new())
}

// RFC 9110 §15.3.6. A 205 still needs its HTTP framing, but the
// destination may never see even a prefix of forbidden content.
pub(super) fn response_limit(status: usize, limit: usize) -> usize {
    if reset_content::publish(status, 1) == 0 { 0 } else { limit }
}

pub fn download<R: BufRead, W: std::io::Write>(r: &mut R, h: &Head, out: &mut W, limit: usize) -> Option<Trailers> {
    pump_bounded(r, h, out, response_limit(h.status, limit))
}

pub fn read_body<R: BufRead>(r: &mut R, h: &Head) -> Option<Vec<u8>> {
    read_sections(r, h).map(|(body, _)| body)
}

pub fn read_sections<R: BufRead>(r: &mut R, h: &Head) -> Option<(Vec<u8>, Trailers)> {
    let mut data = Vec::new();
    let trailers = pump(r, h, &mut data)?;
    if reset_content::publish(h.status,data.len()) == 0 { return None; }
    Some((data, trailers))
}
