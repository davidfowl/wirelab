use crate::extensions::{bws, parameter_value, take_token};

pub struct Expectations {
    pub state: usize,
    empty: usize,
}

fn assignment(s: &[u8], i: &mut usize) -> Option<()> {
    if *i == s.len() || s[*i] != b'=' {
        return None;
    }
    *i += 1;
    parameter_value(s, i)
}

impl Expectations {
    pub fn new() -> Self {
        Self { state: 0, empty: 0 }
    }

    pub fn push(&mut self, s: &[u8]) -> Option<()> {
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
                let mut bare = s[start..i].eq_ignore_ascii_case(b"100-continue");
                if i < s.len() && s[i] == b'=' {
                    bare = false;
                    assignment(s, &mut i)?;
                    bws(s, &mut i);
                    while i < s.len() && s[i] == b';' {
                        i += 1;
                        bws(s, &mut i);
                        if i == s.len() || s[i] == b';' || s[i] == b',' {
                            continue;
                        }
                        take_token(s, &mut i)?;
                        assignment(s, &mut i)?;
                        bws(s, &mut i);
                    }
                }
                self.state = crate::invitation_table::step(self.state, bare);
                bws(s, &mut i);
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
}
