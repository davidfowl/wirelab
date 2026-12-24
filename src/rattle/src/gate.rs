// Generated from lean/Expect.lean. Each row covers grant, hint and terminal.
pub const MAX_INTERIM: usize = 16;
pub fn step(sent: bool, status: usize, seen: usize) -> u8 {
    if seen >= MAX_INTERIM { return 2; }
    let row = if sent { 3 } else { 0 };
    let col = match status { 100 => 0, 102..=199 => 1, _ => 2 };
    [1, 0, 2, 0, 0, 2][row + col]
}
