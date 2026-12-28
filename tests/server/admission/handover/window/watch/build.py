"""Build three native examples from the same watcher, changing only the wait after progress."""
import argparse
from hashlib import sha256
from pathlib import Path

from tests.server.admission.handover.window import preimage
from ...clock import probe
from ..build import ROOT

POLICIES = ("current", "bounded", "long")


def policy(source, name):
    if name == "current":
        return source
    if name not in POLICIES:
        raise ValueError(name)
    # Take exactly one snapshot per turn. Do not skip a protected oldest
    # peer and close a younger one. The second turn rechecks the ranking.
    source = probe.change(source, "let quiet = patience(listener.moved.load(.SeqCst), now)",
                          "let moved = listener.moved.load(.SeqCst)\n    let quiet = patience(moved, now)")
    source = probe.change(source, "longest(table, now, quiet)", "longest(table, now, quiet, moved)", 2)
    source = probe.change(source, "now: u64, quiet: u64) -> Option<u64>",
                          "now: u64, quiet: u64, moved: u64) -> Option<u64>")
    wait = "600000000" if name == "bounded" else "QUIET_NS"
    return probe.change(source, "    found\n}", f"""    if found is .Some(_) && protected_wait(since, moved, now) {{ return .None }}
    found
}}

priv fn protected_wait(since: u64, moved: u64, now: u64) -> bool {{
    moved != 0 && moved >= since && now - since < {wait}
}}""")


def build(work, name):
    dest = work / name
    preimage.prepare(dest)
    path = dest / "src/blood/room.blood"
    path.write_text(policy(path.read_text(), name))
    binary = probe.compile_example(dest)
    print(name, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("name", choices=POLICIES)
    args = parser.parse_args()
    build(args.work, args.name)
