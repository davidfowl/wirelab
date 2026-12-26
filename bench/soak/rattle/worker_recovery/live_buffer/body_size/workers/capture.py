"""Read cumulative worker counters on the existing quiet connection."""
import argparse
import csv
from pathlib import Path
from time import monotonic_ns
from unittest.mock import patch

from bench.soak import run
from ....report import require
from ....workers.measure import COUNT, query
from ...capture import ROUNDS
from ..compare import capture, plan

KINDS = ("upload", "echo", "probe")
HEADER = ["work", "start", "period", "outside", "sent", "received", "kind",
          *(f"w{i}" for i in range(COUNT))]


def decode(body):
    values = body.split()
    require(len(values) == COUNT * len(KINDS) and all(v.isdigit() for v in values),
            "invalid visit counters")
    return [list(map(int, values[i::len(KINDS)])) for i in range(len(KINDS))]


def collect(folder, binary, digest):
    # The parent creates the folder. Open the log on the first successful
    # snapshot and keep it even if a later period fails.
    original = run.ask
    expected = iter((name, start, p) for name, start in plan() for p in range(ROUNDS))
    outside = 0
    stream = None

    async def observe(port, path):
        nonlocal outside, stream, writer
        if path == b"/free":
            result = await original(port, path)
            outside += 1
            return result
        require(path == b"/settle", "unexpected quiet query")
        identity = next(expected)
        sent = monotonic_ns()
        body = await query(port, b"/settle?workers")
        received = monotonic_ns()
        if stream is None:
            stream = (folder / "workers.csv").open("x")
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(HEADER)
        for kind, counters in zip(KINDS, decode(body), strict=True):
            writer.writerow([*identity, outside, sent, received, kind, *counters])
        stream.flush()
        outside = 0
        return body

    writer = None
    try:
        with patch.object(run, "ask", observe):
            result = capture(folder, binary, digest)
        require(not outside and next(expected, None) is None, "incomplete snapshots")
        return result
    finally:
        if stream is not None:
            stream.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args()
    raise SystemExit(collect(args.folder, args.binary, args.sha256))
