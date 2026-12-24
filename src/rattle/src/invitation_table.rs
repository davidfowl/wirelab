// Generated from lean/Invitation.lean via generate.py. Columns are other, bare 100-continue.
pub fn step(state: usize, bare: bool) -> usize {
    let cells = [2, 1, 2, 1, 2, 2];
    cells[state * 2 + bare as usize]
}
