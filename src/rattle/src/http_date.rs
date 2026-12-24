use std::time::{SystemTime, UNIX_EPOCH};
use crate::date::calendar;

pub const MODIFIED: u64 = 20000229123456;
pub const HEADER: &str = "Last-Modified: Tue, 29 Feb 2000 12:34:56 GMT\r\n";

fn digits(input: &[u8]) -> Option<u64> {
    let mut result = 0;
    for b in input {
        if !b.is_ascii_digit() { return None; }
        result = result * 10 + (b - b'0') as u64;
    }
    Some(result)
}

fn suffix(month: u64, day: u64, hour: u64, minute: u64, second: u64) -> u64 {
    (((month * 100 + day) * 100 + hour) * 100 + minute) * 100 + second
}

fn window_year(yy: u64, rest: u64, seconds: u64) -> Option<u64> {
    let (year, month, day) = calendar(seconds / 86400)?;
    let today = suffix(month as u64 + 1, day, seconds / 3600 % 24, seconds / 60 % 60, seconds % 60);
    let limit = year + if rest <= today { 50 } else { 49 };
    Some(limit - (limit - yy) % 100)
}

pub fn parse(s: &[u8], now: impl FnOnce() -> Option<u64>) -> Option<u64> {
    let (weekday, day, name, y, t) = if s.len() == 29 && s[3] == b',' {
        if [s[4],s[7],s[11],s[16]] != [32;4] || &s[25..] != b" GMT" { return None; }
        (&s[..3], &s[5..7], &s[8..11], &s[12..16], &s[17..25])
    } else if s.len() == 24 {
        if [s[3],s[7],s[10],s[19]] != [32;4] { return None; }
        (&s[..3], if s[8] == 32 { &s[9..10] } else { &s[8..10] }, &s[4..7], &s[20..], &s[11..19])
    } else {
        let i = s.iter().position(|&b| b == b',')?;
        if !(6..=9).contains(&i) || s.len()!=i+24 || s[i+1]!=32 { return None; }
        let d = &s[i+2..];
        if d[2]!=45 || d[6]!=45 || d[9]!=32 || &d[18..]!=b" GMT" { return None; }
        (&s[..i], &d[..2], &d[3..6], &d[7..9], &d[10..18])
    };
    if t[2]!=58 || t[5]!=58 { return None; }
    let (h,m,sec) = (digits(&t[..2])?,digits(&t[3..5])?,digits(&t[6..])?);
    let month = b"JanFebMarAprMayJunJulAugSepOctNovDec".chunks_exact(3).position(|x| x==name)?;
    let day = digits(day)?;
    if day==0 || h>23 || m>59 || sec>60 { return None; }
    let rest = suffix(month as u64+1,day,h,m,sec);
    let short = y.len()==2;
    let year = if short { window_year(digits(y)?,rest,now()?)? } else { digits(y)? };
    if !(1900..=9999).contains(&year) { return None; }
    let feb = if year%4==0 && (year%100!=0 || year%400==0) { 29 } else { 28 };
    let lengths = [31,feb,31,30,31,30,31,31,30,31,30,31];
    if day>lengths[month] || (sec==60 && (h!=23 || m!=59 || day!=lengths[month])) { return None; }
    let n = year-1;
    let ordinal = n*365+n/4-n/100+n/400+lengths[..month].iter().sum::<u64>()+day-1;
    let expected = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"][(ordinal%7) as usize].as_bytes();
    if weekday != (if short { expected } else { &expected[..3] }) { return None; }
    Some(year*10000000000+rest)
}

#[derive(Default)]
pub struct DateField {
    seen: bool,
    pub stamp: Option<u64>,
}
impl DateField {
    pub fn push(&mut self, value: &[u8]) {
        self.stamp = if self.seen { None } else {
            parse(value, || Some(SystemTime::now().duration_since(UNIX_EPOCH).ok()?.as_secs()))
        };
        self.seen = true;
    }
}
