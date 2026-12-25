// RFC 9112 section 7.1.1. Skip extensions only after validating their syntax.
use crate::message::{number, token};

pub fn bws(s: &[u8], i: &mut usize) {
    while *i < s.len() && (s[*i] == 32 || s[*i] == 9) {
        *i += 1;
    }
}

pub fn take_token(s: &[u8], i: &mut usize) -> Option<()> {
    let start = *i;
    while *i < s.len() && token(s[*i]) {
        *i += 1;
    }
    if *i == start {
        return None;
    }
    Some(())
}

pub fn size(s: &[u8]) -> Option<usize> {
    let mut i = 0;
    while i < s.len() && s[i].is_ascii_hexdigit() {
        i += 1;
    }
    if i == 0 { return None; }
    // RFC 9112 §7.1. A size too large to count is still a size. Report it as
    // larger than any limit, so the reader answers 413 like C# and Blood and
    // never wraps it to a small one (CVE-2013-2028, CVE-2015-3183).
    let Some(n) = number(&s[..i], 16) else { return Some(usize::MAX); };
    if !crate::extension_table::valid(&s[i..]) { return None; }
    Some(n)
}

pub fn parameter_value(s: &[u8], i: &mut usize) -> Option<()> {
    if *i < s.len() && s[*i] == b'"' {
        *i += 1;
        loop {
            if *i >= s.len() {
                return None;
            }
            let mut b = s[*i];
            *i += 1;
            if b == b'"' {
                break;
            }
            if b == 92 {
                if *i >= s.len() {
                    return None;
                }
                b = s[*i];
                *i += 1;
            }
            if b == 127 || (b < 32 && b != 9) {
                return None;
            }
        }
    } else {
        take_token(s, i)?;
    }
    Some(())
}
