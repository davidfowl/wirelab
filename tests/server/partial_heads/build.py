"""Build the original public example and partial-head experiments."""
import argparse
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..slow_replies.dispatch.build import edit
from ..slow_replies.wait.build import PIN, digest, prepare

POLICIES = ("copy", "move", "bounded")
SIZE_POLICIES = ("copy", "spare", "bounded")
COPY = "        visit.head.push_bytes(rx.view_of())"
TRANSFER = "        visit.head = std.mem.replace<std.bytes.Bytes>(mut rx, std.bytes.Bytes.new())"


def change(wire, policy):
    path = wire / "idle.blood"
    if policy == "copy":
        return
    if policy == "move":
        edit(path, (COPY, TRANSFER))
        return
    if policy not in ("bounded", "spare", "rounded"):
        raise ValueError(policy)
    # Keep a small prefix in the minimum block used by Bytes.push_bytes.
    # Otherwise allow at most one doubling. A pipelined prefix can have
    # inherited the spare space of a much larger previous message.
    if policy == "bounded":
        edit(path, (COPY, """        if rx.cap() <= 64 || rx.cap() <= 2 * rx.len() {
    """ + TRANSFER + """
        } else {
    """ + COPY + """
        }"""))
    if policy == "rounded":
        edit(path, (COPY, """        let cap = rx.cap()
        if (cap & (cap - 1)) == 0 && (cap <= 64 || cap <= 2 * rx.len()) {
    """ + TRANSFER + """
        } else {
            let wanted: u64 = 64
            while wanted < rx.len() { wanted *= 2 }
            visit.head = std.bytes.Bytes.with_capacity(wanted)
    """ + COPY + """
        }"""))
    edit(path,
         ("        match (arrived(peer, mut rx)?) {\n            // The parser", """        let spare = rx.cap() - rx.len()
        let room = if spare == 0 { rx.cap() } else { spare }
        let ask = if rx.len() != 0 && room < IO_BLOCK_BYTES { room } else { IO_BLOCK_BYTES }
        match (arrived_upto(peer, mut rx, ask)?) {
            // The parser"""),
         ("    match (try std.sys.Net.recv_upto(peer, mut rx, IO_BLOCK_BYTES)) {", """    arrived_upto(peer, mut rx, IO_BLOCK_BYTES)?
}

priv fn arrived_upto(peer: std.os.Fd, mut rx: std.bytes.Bytes, ask: u64) -> Option<Next> needs { std.sys.Net } fails { std.sys.IoError } {
    match (try std.sys.Net.recv_upto(peer, mut rx, ask)) {"""))


def build(out, policy, trace=False, size=False):
    with TemporaryDirectory() as folder:
        tree = Path(folder) / "src"
        prepare(tree, "ordinary")
        change(tree / "src/blood", policy)
        if trace:
            from .trace import instrument
            instrument(tree / "src/blood", policy, size)
        example = tree / "examples/blood"
        for command in (["check"], ["lint"], ["build", "-o", "hello"]):
            subprocess.run(["blood", *command], cwd=example, check=True)
        shutil.copy(example / "hello", out)
    print(PIN, policy, trace, digest(out), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--size", action="store_true", help="compare the read policy separately")
    parser.add_argument("--only", choices=(*POLICIES, "spare", "rounded"))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)
    policies = SIZE_POLICIES if args.size else POLICIES
    if args.only and args.only not in policies and not (args.size and args.only == "rounded"):
        parser.error("policy is outside selected experiment")
    for policy in (args.only,) if args.only else policies:
        build(args.out.resolve() / policy, policy, args.trace, args.size)
