// Generated from lean/ReplyGuard.lean. Columns count framing field kinds.
pub fn allows(status: usize, sized: bool, coded: bool) -> bool {
    let row = if status < 200 || status == 204 { 1 } else { 0 };
    let col = (sized as usize) + (coded as usize);
    [1, 1, 0, 1, 0, 0][row * 3 + col] == 1
}
