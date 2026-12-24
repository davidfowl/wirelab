// Generated from lean/Codings.lean via generate.py. Columns are other, chunked.
pub fn step(state: usize, chunked: bool) -> usize {
    let cells = [1, 2, 1, 2, 3, 4, 3, 4, 4, 4];
    cells[state * 2 + chunked as usize]
}
