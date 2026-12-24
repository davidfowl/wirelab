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

pub fn imf(seconds: u64) -> Option<String> {
    let days = seconds / 86400;
    let (year, month, day) = calendar(days)?;
    let weekdays = ["Thu", "Fri", "Sat", "Sun", "Mon", "Tue", "Wed"];
    let months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                  "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    Some(format!(
        "{}, {:02} {} {} {:02}:{:02}:{:02} GMT",
        weekdays[(days % 7) as usize], day, months[month], year,
        seconds / 3600 % 24, seconds / 60 % 60, seconds % 60
    ))
}

pub fn start(status: &str) -> Option<String> {
    let seconds = SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs();
    Some(format!("HTTP/1.1 {}\r\nDate: {}\r\n", status, imf(seconds)?))
}

pub fn reject<W: Write>(out: &mut W, status: &str) -> Option<()> {
    let head = format!("{}Connection: close\r\nContent-Length: 0\r\n\r\n", start(status)?);
    out.write_all(head.as_bytes()).ok()
}
