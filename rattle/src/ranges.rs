use crate::http_date::{DateField, MODIFIED};
use crate::message::trim;
use std::ops::Range;

fn number(digits: &[u8], n: usize) -> Option<usize> {
    let mut x: usize = 0;
    for d in digits {
        if !d.is_ascii_digit() { return None; }
        x = x.saturating_mul(10).saturating_add((d-b'0') as usize).min(n);
    }
    Some(x)
}

fn significant(mut s: &[u8]) -> &[u8] {
    while s.first() == Some(&b'0') { s=&s[1..]; }
    s
}

fn member(d: &[u8], n: usize) -> Option<Range<usize>> {
    let dash=d.iter().position(|&b| b==b'-')?;
    if d.len()==1 { return None; }
    let (left,right)=(&d[..dash],&d[dash+1..]);
    let a=number(left,n)?;
    let b=number(right,n)?;
    if left.is_empty() { return Some(n-b..n); }
    if right.is_empty() { return Some(a..n); }
    let (l,r)=(significant(left),significant(right));
    if (l.len(),l) > (r.len(),r) { return None; }
    Some(a..b.saturating_add(1).min(n))
}

fn parse(d: &[u8], n: usize) -> Option<Range<usize>> {
    if n==0 || !d.get(..6)?.eq_ignore_ascii_case(b"bytes=") { return None; }
    let (mut empty,mut count)=(0,0);
    let mut span=0..0;
    for part in d[6..].split(|&c| c==b',').map(trim) {
        if part.is_empty() {
            empty+=1;
            if empty>16 { return None; }
            continue;
        }
        count+=1;
        if count>16 { return None; }
        let item=member(part,n)?;
        if item.is_empty() { continue; }
        if span.is_empty() { span=item; }
        else {
            if item.start.saturating_sub(span.end)>63 || span.start.saturating_sub(item.end)>63 { return None; }
            span=span.start.min(item.start)..span.end.max(item.end);
        }
    }
    (count!=0).then_some(span)
}

pub fn select(fields: &[(String,Vec<u8>)], n: usize) -> (usize,Range<usize>,bool) {
    let mut input=fields.iter().filter(|(name,_)| name=="range");
    let Some((_,d))=input.next() else { return (200,0..n,false); };
    if input.next().is_some() { return (200,0..n,false); }
    let mut guards=fields.iter().filter(|(name,_)| name=="if-range");
    let guard=guards.next();
    let enabled=match guard {
        None => true,
        Some((_,value)) => {
            let mut date=DateField::default();
            date.push(value);
            guards.next().is_none() && (value==b"\"ok,v1\"" || date.stamp==Some(MODIFIED))
        }
    };
    let plan=parse(d,n);
    let row=match &plan { None=>0, Some(r) if r.is_empty()=>1, _=>2 };
    let status=crate::range_gate_table::step(row,enabled);
    (status,plan.unwrap_or(0..n),guard.is_some())
}

const LIMIT: usize = 16 * 1024 * 1024;
pub fn offset(s: &[u8]) -> Option<usize> {
    if s.is_empty() { return None; }
    number(s,LIMIT+1)
}

pub fn validate(status: usize, fields: &[(String, Vec<u8>)], a: usize, b: usize, size: usize) -> Option<String> {
    if status==200 { return Some(String::new()); }
    let mut values=fields.iter().filter(|(k,_)| k=="content-range");
    let Some((_,v))=values.next() else { return (status==416).then_some(String::new()); };
    if values.next().is_some() || !v.get(..6)?.eq_ignore_ascii_case(b"bytes ") { return None; }
    let mut parts=v[6..].split(|&c| c==b'/');
    let span=parts.next()?;
    let total=parts.next()?;
    if parts.next().is_some() { return None; }
    if status==416 { offset(total)?; return (span==b"*").then_some(String::new()); }
    if fields.iter().any(|(k,v)| k=="content-type" && trim(v.split(|&b| b==b';').next().unwrap_or_default()).eq_ignore_ascii_case(b"multipart/byteranges")) { return None; }
    let dash=span.iter().position(|&c| c==b'-')?;
    let first=offset(&span[..dash])?;
    let last=offset(&span[dash+1..])?;
    if total!=b"*" && offset(total)?<=last { return None; }
    (status==206 && a<=first && first<=last && last<=b && size==last-first+1).then(|| format!(" {first}-{last}"))
}
