"""Build ordinary and switchable copies from the same Blood implementation."""
import argparse
from hashlib import sha256
from pathlib import Path

from ...clock.probe import HELLO, change, compile_example, prepare
from ..attribution.build import prepare_runtime
from ..build import ROOT

RULE = """
// #303. Give the last handover at most 400 ms, within a 700 ms idle
// window. While handovers remain recent keep the existing one second.
priv fn gap_threshold(mine: u64, now: u64, moved: u64) -> u64 {
    let ordinary = patience(moved, now)
    if moved < mine || ordinary == QUIET_NS { return ordinary }
    let gap: u64 = 400000000
    let cap: u64 = 700000000
    let offset = moved - mine
    if offset < cap - gap { offset + gap } else { cap }
}
"""


def build(work, runtime):
    dest = work / "gap" / ("runtime" if runtime else "plain")
    path = dest / "src/blood/idle.blood"
    if runtime:
        prepare_runtime(dest)
        app = dest / HELLO / "main.blood"
        app.write_text(change(app.read_text(), "ms != 100 && ms != 700",
                              "ms != 100 && ms != 400 && ms != 700"))
        source = change(path.read_text(), "let threshold = if moved >= mine",
                        """let threshold = if listener.window_ns == 400000000 {
        gap_threshold(mine, now, moved)
    } else if moved >= mine""")
    else:
        prepare(dest, ROOT)
        source = change(path.read_text(), "if now - mine < patience(listener.moved.load(.SeqCst), now)",
                        "if now - mine < gap_threshold(mine, now, listener.moved.load(.SeqCst))")
    path.write_text(source + RULE)
    binary = compile_example(dest)
    print(dest.name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    build(args.work, True)
    build(args.work, False)
