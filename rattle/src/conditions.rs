use crate::message::trim;

pub const VALIDATOR: &str = "ETag: \"ok,v1\"\r\n";

#[derive(Default)]
struct Tags {
    present: bool,
    star: bool,
    hit: bool,
    empty: usize,
}

impl Tags {
    fn push(&mut self, mut input: &[u8], strong: bool) -> Option<()> {
        if self.star || (self.present && input == b"*") {
            return None;
        }
        self.present = true;
        if input == b"*" {
            self.star = true;
            return Some(());
        }
        loop {
            input = trim(input);
            if input.is_empty() || input.starts_with(b",") {
                self.empty += 1;
                if self.empty > 16 {
                    return None;
                }
            } else {
                let weak = input.starts_with(b"W/");
                if weak {
                    input = &input[2..];
                }
                let rest = input.strip_prefix(b"\"")?;
                let mut i=0;
                loop {
                    match crate::tag_table::step(*rest.get(i)?) {
                        2 => break,
                        1 => i+=1,
                        _ => return None,
                    }
                }
                self.hit |= (!strong || !weak) && &rest[..i] == b"ok,v1";
                input = trim(&rest[i + 1..]);
            }
            if input.is_empty() {
                return Some(());
            }
            input = input.strip_prefix(b",")?;
        }
    }

    fn matches(&self, current: bool, tagged: bool) -> bool {
        if self.star { current } else { tagged && self.hit }
    }
}

pub fn evaluate(fields: &[(String, Vec<u8>)], path: &str, tagged: bool, write: bool) -> Option<usize> {
    use crate::http_date::{DateField, MODIFIED};
    let mut ius = DateField::default();
    let mut ims = DateField::default();
    let mut required = Tags::default();
    let mut excluded = Tags::default();
    for (name, value) in fields {
        match name.as_str() {
            "if-unmodified-since" => ius.push(value),
            "if-modified-since" => ims.push(value),
            "if-match" => required.push(value, true)?,
            "if-none-match" => excluded.push(value, false)?,
            _ => {}
        }
    }
    let current = tagged || path == "/authority";
    let failed = required.present && !required.matches(current, tagged);
    let blocked = excluded.matches(current, tagged);
    let tag = |present: bool, hit: bool| if !present { 0 } else if hit { 2 } else { 1 };
    let failed = crate::date_gate_table::step(tag(required.present,failed),
        tagged && ius.stamp.is_some_and(|v| v<MODIFIED))!=0;
    let blocked = crate::date_gate_table::step(tag(excluded.present,blocked),
        tagged && !write && ims.stamp.is_some_and(|v| v>=MODIFIED))!=0;
    Some(crate::condition_table::step(2 * failed as usize + blocked as usize, write))
}
