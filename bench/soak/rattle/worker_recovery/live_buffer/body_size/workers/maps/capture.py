"""Read smaps immediately after the existing post-settle VmRSS measurement."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
from unittest.mock import patch

from bench.soak import run
from .....report import require
from ....capture import ROUNDS
from ...compare import plan
from .. import capture
from .observe import KEYS, measure

DIGEST = (Path(__file__).parents[1] / "sha256").read_text().strip()
HEADER = ["work", "start", "period", "quiet_kib", "begin", "end", "group", "regions", *KEYS]


def collect(folder, binary):
    expected = iter((name, start, p) for name, start in plan() for p in range(ROUNDS))
    pending = False
    query, memory = capture.query, run.memory
    stream = None
    writer = None

    async def settle(port, path):
        nonlocal pending
        require(not pending and path == b"/settle?workers", "unexpected snapshot")
        body = await query(port, path)
        pending = True
        return body

    def sample(pid, file, key):
        nonlocal pending, stream, writer
        value = memory(pid, file, key)
        if pending:
            require((file, key) == ("status", "VmRSS"), "expected quiet RSS")
            begin, end, totals = measure(pid)
            identity = next(expected)
            if stream is None:
                stream = files.enter_context((folder / "maps.csv").open("x"))
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(HEADER)
            for name, t in sorted(totals.items()):
                writer.writerow([*identity, value, begin, end, name, t["regions"], *(t[k] for k in KEYS)])
            stream.flush()
            pending = False
        return value

    with ExitStack() as files:
        files.enter_context(patch.object(capture, "query", settle))
        files.enter_context(patch.object(run, "memory", sample))
        result = capture.collect(folder, binary, DIGEST)
        require(not pending and next(expected, None) is None, "missing smaps sample")
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    raise SystemExit(collect(args.folder, args.binary))
