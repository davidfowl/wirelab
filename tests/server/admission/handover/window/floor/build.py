"""Keep the 100 ms poll interval and only change the idle threshold."""
import argparse
from hashlib import sha256
from pathlib import Path

from ...clock import probe
from ..build import ROOT


def build(work, kind):
    dest = work / "floor" / kind
    probe.prepare(dest, ROOT)
    if kind == "probe":
        probe.instrument(dest)
    path = dest / "src/blood/idle.blood"
    source = probe.change(path.read_text(), "priv fn patience(",
                          "priv const MIN_IDLE_NS: u64 = 600000000\n\npriv fn patience(")
    path.write_text(probe.change(source, "{ QUIET_NS } else { CROWD_INTERVAL_NS }",
                                "{ QUIET_NS } else { MIN_IDLE_NS }"))
    binary = probe.compile_example(dest)
    print(kind, sha256(binary.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("kind", choices=("plain", "probe"))
    args = parser.parse_args()
    build(args.work, args.kind)
