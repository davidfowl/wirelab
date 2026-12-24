// Generated from lean/ByteRanges.lean. Rows: ignore, unsatisfied, partial. Columns: disabled, enabled.
pub fn step(plan: usize, enabled: bool) -> usize {
    const CELLS: [usize; 6] = [200, 200, 200, 416, 200, 206];
    CELLS[plan * 2 + enabled as usize]
}
