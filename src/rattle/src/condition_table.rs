// Generated from lean/Conditions.lean. Bits: failed If-Match, excluded, write.
pub fn step(predicates: usize, write: bool) -> usize {
    const CELLS: [usize; 8] = [0, 0, 304, 412, 412, 412, 412, 412];
    CELLS[predicates * 2 + write as usize]
}
