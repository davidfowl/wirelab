// RFC 9110 §§5.6.1 and 10.1.4. Each push is one complete field occurrence.
use crate::extensions::{bws, parameter_value, take_token};
use crate::policy::Transfer;
fn quality(q: &[u8]) -> bool {
    if q.is_empty() || q.len() > 5 || (q[0] != b'0' && q[0] != b'1') {
        return false;
    }
    if q.len() == 1 {
        return true;
    }
    let max = if q[0] == b'1' { b'0' } else { b'9' };
    q[1] == b'.' && q[2..].iter().all(|&c| c >= b'0' && c <= max)
}

pub struct Chain {
    pub willing: bool,
    state: usize,
    present: bool,
    unsupported: bool,
    empty: usize,
}

impl Chain {
    pub fn new() -> Self {
        Self {
            state: 0,
            willing: false,
            present: false,
            unsupported: false,
            empty: 0,
        }
    }

    pub fn push(&mut self, s: &[u8]) -> Option<()> {
        self.scan(s, false)
    }

    pub fn preference(&mut self, s: &[u8]) -> Option<()> {
        self.scan(s, true)
    }

    fn scan(&mut self, s: &[u8], preferences: bool) -> Option<()> {
        self.present = true;
        let mut i = 0;
        loop {
            bws(s, &mut i);
            if i == s.len() || s[i] == b',' {
                self.empty += 1;
                if self.empty > 16 {
                    return None;
                }
            } else {
                let start = i;
                take_token(s, &mut i)?;
                let chunk = s[start..i].eq_ignore_ascii_case(b"chunked");
                let trailer = preferences && s[start..i].eq_ignore_ascii_case(b"trailers");
                if preferences && chunk {
                    return None;
                }
                let mut weighted = false;
                bws(s, &mut i);
                while i < s.len() && s[i] == b';' {
                    if chunk || trailer || weighted {
                        return None;
                    }
                    i += 1;
                    bws(s, &mut i);
                    let name = i;
                    take_token(s, &mut i)?;
                    weighted = preferences && s[name..i].eq_ignore_ascii_case(b"q");
                    if !weighted {
                        bws(s, &mut i);
                    }
                    if i == s.len() || s[i] != b'=' {
                        return None;
                    }
                    i += 1;
                    if !weighted {
                        bws(s, &mut i);
                    }
                    let value = i;
                    parameter_value(s, &mut i)?;
                    if weighted && !quality(&s[value..i]) {
                        return None;
                    }
                    bws(s, &mut i);
                }
                if preferences {
                    self.willing |= trailer;
                } else {
                    self.state = crate::coding_table::step(self.state, chunk);
                    self.unsupported |= !chunk;
                }
            }
            if i == s.len() {
                return Some(());
            }
            if s[i] != b',' {
                return None;
            }
            i += 1;
        }
    }

    pub fn finish(self) -> Option<(Transfer, bool)> {
        let coding = match self.state {
            0 if !self.present => Transfer::Absent,
            1 | 3 => Transfer::Other,
            2 => Transfer::Chunked,
            _ => return None,
        };
        Some((coding, self.unsupported))
    }
}
