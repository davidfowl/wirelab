// Generated from lean/Methods.lean. GET, HEAD, POST, OPTIONS, unsupported.
pub fn step(resource: usize, verb: usize) -> usize {
    const CELLS: [usize; 20] = [
        404, 404, 404, 404, 501,
        0, 0, 405, 204, 501,
        405, 405, 0, 204, 501,
        0, 405, 405, 204, 501,
    ];
    CELLS[resource * 5 + verb]
}

pub fn allow(resource: usize) -> &'static str {
    ["", "GET, HEAD, OPTIONS", "POST, OPTIONS", "GET, OPTIONS"][resource]
}
