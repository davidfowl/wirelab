// Generated from lean/Policy.lean via generate.py.

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Mode { Empty, Fixed, Chunks, Eof, Switch, Reject }
#[derive(Clone, Copy)]
pub enum Role { Request, Response, NoBody, Handoff }
#[derive(Clone, Copy)]
pub enum Transfer { Absent, Chunked, Other, Invalid }
#[derive(Clone, Copy)]
pub enum Length { Absent, Valid, Invalid }

#[cfg(feature = "contracts")]
pub fn select(r: Role, t: Transfer, l: Length) -> Mode {
    match framing::select(r as u8, t as u8, l as u8) {
        0 => Mode::Empty,
        1 => Mode::Fixed,
        2 => Mode::Chunks,
        3 => Mode::Eof,
        4 => Mode::Switch,
        _ => Mode::Reject,
    }
}

#[cfg(not(feature = "contracts"))]
pub fn select(r: Role, t: Transfer, l: Length) -> Mode {
    let table = [
    Mode::Empty, Mode::Fixed, Mode::Reject,
    Mode::Chunks, Mode::Reject, Mode::Reject,
    Mode::Reject, Mode::Reject, Mode::Reject,
    Mode::Reject, Mode::Reject, Mode::Reject,
    Mode::Eof, Mode::Fixed, Mode::Reject,
    Mode::Chunks, Mode::Reject, Mode::Reject,
    Mode::Eof, Mode::Reject, Mode::Reject,
    Mode::Reject, Mode::Reject, Mode::Reject,
    Mode::Empty, Mode::Empty, Mode::Empty,
    Mode::Empty, Mode::Empty, Mode::Empty,
    Mode::Empty, Mode::Empty, Mode::Empty,
    Mode::Empty, Mode::Empty, Mode::Empty,
    Mode::Switch, Mode::Switch, Mode::Switch,
    Mode::Switch, Mode::Switch, Mode::Switch,
    Mode::Switch, Mode::Switch, Mode::Switch,
    Mode::Switch, Mode::Switch, Mode::Switch,
    ];
    table[(r as usize)*12 + (t as usize)*3 + l as usize]
}
