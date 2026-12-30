//! #437. One transition per fresh pair. Only the sampler advances state.
//! Open leaves all fixed budgets in force. See spec/OVERLOAD.md.
//! tests/server/overload/check.py compares this file with Lean.

pub struct Limits {
    pub low: u32,
    pub drain: u32,
    pub refuse: u32,
    pub recovery: u32,
}

pub const OPEN: u32 = 0;
pub const DRAIN: u32 = 1;
pub const REFUSE: u32 = 2;

#[derive(Clone, Copy)]
pub struct Pressure {
    pub mode: u32,
    pub cool: u32,
}

impl Pressure {
    pub fn sample(self, limits: &Limits, cpu: u32, memory: u32) -> Option<Self> {
        if limits.low >= limits.drain || limits.drain >= limits.refuse || limits.refuse > 1000
            || limits.recovery == 0 || limits.recovery > 65535 || self.mode > REFUSE
            || self.cool >= limits.recovery || (self.mode == OPEN && self.cool != 0)
        {
            return None;
        }
        let peak = cpu.max(memory);
        let open = Self { mode: OPEN, cool: 0 };
        if peak > 1000 {
            return Some(open);
        }
        if peak >= limits.refuse {
            return Some(Self { mode: REFUSE, cool: 0 });
        }
        if peak >= limits.drain {
            return Some(Self { mode: self.mode.max(DRAIN), cool: 0 });
        }
        if self.mode == OPEN || peak > limits.low {
            return Some(Self { mode: self.mode, cool: 0 });
        }
        if self.cool + 1 == limits.recovery {
            return Some(open);
        }
        Some(Self { mode: self.mode, cool: self.cool + 1 })
    }
}
