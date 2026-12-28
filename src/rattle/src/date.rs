// IMF-fixdate for origin responses, RFC 9110 §§5.6.7 and 6.6.1.
use std::io::Write;
use std::time::{SystemTime, UNIX_EPOCH};

fn jan1(year: u64) -> u64 {
    let n = year - 1;
    n * 365 + n / 4 - n / 100 + n / 400
}

pub fn calendar(days: u64) -> Option<(u64, usize, u64)> {
    if days >= jan1(10000) - jan1(1970) {
        return None;
    }
    let ordinal = jan1(1970) + days;
    let mut lo = 1970;
    let mut hi = 10000;
    while hi > lo + 1 {
        let mid = (lo + hi) / 2;
        if jan1(mid) <= ordinal {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    let mut rest = ordinal - jan1(lo);
    let feb = if jan1(hi) - jan1(lo) == 366 { 29 } else { 28 };
    let lengths = [31, feb, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    for m in 0..12 {
        if rest < lengths[m] {
            return Some((lo, m, rest + 1));
        }
        rest -= lengths[m];
    }
    None
}

fn two(out: &mut String, value: u64) {
    out.push((b'0' + (value / 10 % 10) as u8) as char);
    out.push((b'0' + (value % 10) as u8) as char);
}

// Every field has a fixed width, so the date is written digit by digit.
fn append(out: &mut String, seconds: u64) -> Option<()> {
    let days = seconds / 86400;
    let (year, month, day) = calendar(days)?;
    let weekdays = ["Thu, ", "Fri, ", "Sat, ", "Sun, ", "Mon, ", "Tue, ", "Wed, "];
    let months = [" Jan ", " Feb ", " Mar ", " Apr ", " May ", " Jun ",
                  " Jul ", " Aug ", " Sep ", " Oct ", " Nov ", " Dec "];
    out.push_str(weekdays[(days % 7) as usize]);
    two(out, day);
    out.push_str(months[month]);
    two(out, year / 100);
    two(out, year % 100);
    out.push(' ');
    two(out, seconds / 3600 % 24);
    out.push(':');
    two(out, seconds / 60 % 60);
    out.push(':');
    two(out, seconds % 60);
    out.push_str(" GMT");
    Some(())
}

pub fn imf(seconds: u64) -> Option<String> {
    let mut out = String::with_capacity(29);
    append(&mut out, seconds)?;
    Some(out)
}

pub fn start(status: &str) -> Option<String> {
    let seconds = SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs();
    let mut out = String::with_capacity(status.len() + 48);
    out.push_str("HTTP/1.1 ");
    out.push_str(status);
    out.push_str("\r\nDate: ");
    append(&mut out, seconds)?;
    out.push_str("\r\n");
    Some(out)
}

pub fn reject<W: Write>(out: &mut W, status: &str) -> Option<()> {
    let head = format!("{}Connection: close\r\nContent-Length: 0\r\n\r\n", start(status)?);
    out.write_all(head.as_bytes()).ok()
}
