"""Build disposable copies of the same example, with and without per-socket tracing."""
import argparse
from hashlib import sha256
from pathlib import Path

from ....clock import probe
from ...build import ROOT
from ..build import RULE


def build(work, policy, kind):
    dest = work / policy / kind
    probe.prepare(dest, ROOT)
    if kind == "probe":
        probe.instrument(dest)
    if policy == "gap":
        path = dest / "src/blood/idle.blood"
        moved = "moved" if kind == "probe" else "listener.moved.load(.SeqCst)"
        path.write_text(probe.change(path.read_text(), f"if now - mine < patience({moved}, now)",
                                    f"if now - mine < gap_threshold(mine, now, {moved})") + RULE)
    binary = probe.compile_example(dest)
    print(policy, kind, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("policy", choices=["current", "gap"])
    args = parser.parse_args()
    for kind in ("probe", "plain"):
        build(args.work, args.policy, kind)
