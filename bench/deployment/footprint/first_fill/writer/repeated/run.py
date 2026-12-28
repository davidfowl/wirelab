"""Replay three groups per process, then measure the same empty listener."""
from hashlib import sha256
from pathlib import Path
import sys
import time
from unittest.mock import patch

from ...paced.retained import run as retained
from ...report import read
from ..growth.run import PAYLOAD, seed

baseline = retained.baseline
original = retained.cycle


def cycle(root, proc, ids, sample, lanes, last, probe):
    before = retained.paced.throttling()
    group = original(root, proc, ids, sample, lanes, last, probe)
    delta = retained.paced.throttling()
    delta.subtract(before)
    group.update(cgroup=dict(delta), body_bytes=len(PAYLOAD), body_sha256=sha256(PAYLOAD).hexdigest())
    if last:
        # The final verified sweep has ended. Require the same process
        # with no established sockets on both sides of the extra pause.
        start = time.monotonic_ns()
        time.sleep(retained.QUIET)
        group["empty_ns"] = time.monotonic_ns() - start
        group["empty"] = sample(empty=True)
        if probe:
            # The older measurement collected only with peers present.
            # Collect again after drain to separate the two heap estimates.
            gc = baseline.run.counters(proc, "collect")
            group["empty_collected"] = dict(peers=retained.drained(ids), pss=baseline.pss(ids), gc=gc)
        if proc.poll() is not None or baseline.identity(proc.pid) != ids:
            raise ValueError("changed process after drain")
    return group


def capture(root, output):
    pins = retained.artifacts(root, nginx=True)
    for path in (root / "probe.jsonl", root / "trials.jsonl"):
        if pins != read(path)[0]:
            raise ValueError(f"artifacts differ from {path.name}")
    for arm in ("stock", "inline"):
        if not (root / arm / "client").samefile(root / "client"):
            raise ValueError("different client")
    with patch.object(baseline, "store", seed), patch.object(retained, "cycle", cycle):
        retained.capture(root, output / "trials.jsonl")


if __name__ == "__main__":
    capture(*[Path(p).resolve() for p in sys.argv[1:]])
