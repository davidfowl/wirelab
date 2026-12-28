"""Vary only the empty head read, leaving body and handover reads alone."""
from ..switch_build import change


def compact(src):
    old = "        match (arrived(peer, mut rx)?) {"
    if src.count(old) != 2:
        raise ValueError("await_head and collect_body expected")
    src = src.replace(old, """        let quantum = if rx.len() == 0 { 512u64 } else { IO_BLOCK_BYTES }
        match (arrived_up_to(peer, mut rx, quantum)?) {""", 1)
    return change(src, """    match (try std.sys.Net.recv_upto(peer, mut rx, IO_BLOCK_BYTES)) {""",
                  """    arrived_up_to(peer, mut rx, IO_BLOCK_BYTES)?
}

priv fn arrived_up_to(peer: std.os.Fd, mut rx: std.bytes.Bytes, limit: u64) -> Option<Next> needs { std.sys.Net } fails { std.sys.IoError } {
    match (try std.sys.Net.recv_upto(peer, mut rx, limit)) {""")
