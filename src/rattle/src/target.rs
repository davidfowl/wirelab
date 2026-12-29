// URI octets stay encoded. Never turn encoded separators into routing syntax.
use std::net::Ipv6Addr;

fn component(bytes: &[u8], path_query: bool) -> bool {
    let mut i = 0;
    while i < bytes.len() {
        let c = bytes[i];
        if c == b'%' {
            if bytes.len() - i < 3
                || !bytes[i + 1].is_ascii_hexdigit()
                || !bytes[i + 2].is_ascii_hexdigit()
            {
                return false;
            }
            // RFC 3986 §7.3. An encoded NUL can end a string early in whatever reads
            // the path next, so `%00` is refused here (#229). See spec/TARGETS.md.
            if &bytes[i + 1..i + 3] == b"00" { return false; }
            i += 3;
        } else if matches!(c, b'0'..=b'9' | b'A'..=b'Z' | b'a'..=b'z' | b'-' | b'.' | b'_' | b'~' | b'!' | b'$'
                | b'&' | b'\'' | b'(' | b')' | b'*' | b'+' | b';' | b'=')
            || (path_query && matches!(c, b',' | b':' | b'@' | b'/' | b'?'))
        {
            i += 1;
        } else {
            return false;
        }
    }
    true
}

pub(crate) fn authority(value: &str, require_port: bool) -> Option<()> {
    let suffix = if value.starts_with('[') {
        let end = value.find(']')?;
        let literal = &value[1..end];
        if literal.starts_with('v') || literal.starts_with('V') {
            if !crate::literal_table::accepts(literal.as_bytes()) { return None; }
        } else {
            literal.parse::<Ipv6Addr>().ok()?;
        }
        &value[end + 1..]
    } else {
        let end = value.find(':').unwrap_or(value.len());
        if end == 0 || !component(&value.as_bytes()[..end], false) {
            return None;
        }
        // No label of a host name may be empty: no leading dot and no two dots in a
        // row. One trailing dot is the usual way to end a full name and stays.
        // RFC 3986 allows empty labels. nginx refuses `..` because a host often
        // becomes part of a path or a lookup key, and we refuse a leading dot too (#107).
        if value.starts_with('.') || value[..end].contains("..") {
            return None;
        }
        &value[end..]
    };
    if suffix.is_empty() && !require_port {
        return Some(());
    }
    let port = suffix.strip_prefix(':')?;
    if port.is_empty() { return (!require_port).then_some(()); }
    if !port.bytes().all(|x| x.is_ascii_digit()) {
        return None;
    }
    port.parse::<u16>().ok()?;
    Some(())
}

pub(crate) fn origin(raw: &str) -> bool {
    raw.starts_with('/') && component(raw.as_bytes(), true)
}

// RFC 9110 §7.4. A request for an https resource must arrive over a
// connection secured for that origin. This listener speaks cleartext and
// cannot tell a trusted gateway from anyone else, so it answers 421. Call
// after resolve has accepted the whole target. See spec/TARGETS.md.
pub(crate) fn misdirected(raw: &str) -> bool {
    raw.as_bytes().get(..8).is_some_and(|start| start.eq_ignore_ascii_case(b"https://"))
}

pub fn resolve(method: &str, raw: &str, host: &str) -> Option<(String, String)> {
    authority(host, false)?;
    resolve_target(method, raw, host)
}

/// HTTP/1.0 did not require Host. The authority is then empty, unless the
/// target names one.
pub fn resolve_without_host(method: &str, raw: &str) -> Option<(String, String)> {
    resolve_target(method, raw, "")
}

fn resolve_target(method: &str, raw: &str, host: &str) -> Option<(String, String)> {
    if method == "CONNECT" {
        authority(raw, true)?;
        return Some((raw.to_string(), raw.to_string()));
    }
    if raw == "*" {
        if method != "OPTIONS" { return None; }
        return Some((raw.to_string(), host.to_string()));
    }
    if raw.starts_with('/') {
        if !origin(raw) { return None; }
        return Some((raw.to_string(), host.to_string()));
    }
    let (scheme, rest) = raw.split_once("://")?;
    if !(scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https")) {
        return None;
    }
    let end = rest.find(|c| c == '/' || c == '?').unwrap_or(rest.len());
    let origin = &rest[..end];
    authority(origin, false)?;
    let path = &rest[end..];
    if !component(path.as_bytes(), true) {
        return None;
    }
    // RFC 9112 §3.2.4. Without a path OPTIONS asks about the server, not about "/".
    let target = if path.is_empty() && method == "OPTIONS" {
        "*".to_string()
    } else if path.starts_with('/') {
        path.to_string()
    } else {
        format!("/{}", path)
    };
    Some((target, origin.to_string()))
}
