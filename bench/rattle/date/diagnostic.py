"""Check the worker Date branch on the native header fixture only."""
import argparse
from email.utils import formatdate
from functools import partial
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from . import wire
from .trial import pins, prior, require

PIN = "b6c96e2e8d83142961b9754714ffc8ea7db5b6575a8e8d820a5617a6f7b81043"


def capture(path, folder):
    prior.clean()
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "cores")
    binary = folder/"diagnostic"
    with patch.dict(pins.PINS, diagnostic=PIN):
        pins.verify({"diagnostic": binary})
        with path.open("x") as out, tempfile.TemporaryFile() as trace:
            row = dict(sha256=PIN, ends=[])
            server = partial(wire.run.server, stderr=trace)
            read = wire.response

            def checked(*args):
                # The next request cannot start until this function returns.
                headers = read(*args)
                row["ends"].append(os.fstat(trace.fileno()).st_size)
                return headers

            with patch.object(wire.run, "server", server), patch.object(wire, "response", checked):
                try:
                    row["samples"] = wire.live(binary)
                except (AssertionError, OSError, RuntimeError, ValueError) as error:
                    row["failure"] = repr(error)
            trace.seek(0)
            row["stderr"] = trace.read().decode("ascii", errors="replace")
            print(json.dumps(row), file=out)
        pins.verify({"diagnostic": binary})


def check(row):
    require("failure" not in row, row.get("failure", "diagnostic"))
    require(row["sha256"] == PIN, "pin")
    wire.check(row["samples"])
    trace = row["stderr"]
    require(trace.isascii(), "trace")
    before = 0
    workers = 8
    previous = -1
    seen = {}
    for sample, end in zip(row["samples"], row["ends"], strict=True):
        require(type(end) is int and before < end <= len(trace), "missing branch")
        line = trace[before:end]
        require(line.endswith("\n") and line.count("\n") == 1, "one mark")
        name, second, event = line[:-1].split(" ")
        require(name == "date" and second.isdecimal() and event in ("hit", "miss"), "event")
        require(str(int(second)) == second, "canonical second")
        require(formatdate(int(second), usegmt=True) == sample[5][0], "sampled second")
        require(event == "miss" or second in seen, "hit before miss")
        counts = seen.setdefault(second, dict(hit=0, miss=0))
        counts[event] += 1
        # Sequential requests, one store, distinct seconds in increasing order.
        # An entry cannot miss twice in a second without an intervening tick.
        require(int(second) >= previous, "clock regression")
        previous = int(second)
        require(counts["miss"] <= workers, "worker bound")
        before = end
    require(before == len(trace), "extra marks")
    require(any(group["hit"] for group in seen.values()), "no reuse")
    return seen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve())
    print(check(json.loads(args.path.read_text())))
