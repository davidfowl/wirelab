// Generated from lean/DateGate.lean. Rows: absent, passes, fails. Columns: date inactive, active.
pub fn step(tag: usize, date: bool) -> usize {
    const CELLS: [usize; 6] = [0, 1, 0, 0, 1, 1];
    CELLS[tag * 2 + date as usize]
}
