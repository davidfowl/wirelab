// Generated from lean/Upgrade.lean. Columns are other, exact match. Skip empty members.
pub fn step(state: usize, hit: bool) -> usize {
    const CELLS: [usize; 8] = [2, 1, 3, 3, 2, 3, 3, 3];
    CELLS[state*2 + hit as usize]
}
