"""Vary the native Rattle pending reply allowance on a single worker."""
import argparse
import json
from pathlib import Path

from . import report, run
from tests.library import outcomes as host
from tests.server.writer_pressure.check import identity

# RFC 9112 §7.1. A subsequent nonfinal chunk, without extensions.
FRAMED = len(b"10000\r\n") + 65536 + len(b"\r\n")
CASES = (("tight", None), ("pieces", 0), ("tight", FRAMED - 1),
         ("tight", FRAMED), ("tight", FRAMED + 1), ("tight_stream", FRAMED))


def schedule():
    for block, cases in enumerate((CASES, reversed(CASES)), 1):
        for mode, limit in cases:
            yield block, mode, limit


def upload(binary, limit):
    """Hold all private upload credit, refuse a competitor, then reuse it."""
    limits = 4 if limit is None else f"4:{limit}"
    command = [binary, "--outcomes-buffered"]
    with host.Server(command, workers=2, memory=limits) as server:
        post = host.POST + host.FIXED + b"\r\n"
        with server.connect(post % b"/hold" + b"abcd") as held:
            server.expect("entered")
            with server.connect(post % b"/ok") as refused:
                host.read_head(refused, 503)
                server.expect("Overloaded")
            server.tell("release")
            host.read_ok(held)
            server.expect("Completed")
        with server.connect(post % b"/ok" + b"abcd") as admitted:
            host.read_ok(admitted)
            server.expect("Completed")
        server.stop("Drained")


def replay(rows):
    order = [(r["block"], r["mode"], r.get("pending_bytes")) for r in rows]
    report.require(order == list(schedule()), "missing or reordered budget case")
    for row in rows:
        report.require(row["workers"] == 1, "extra worker")
        fits = row["mode"] == "tight" and row.get("pending_bytes", 4) >= FRAMED
        report.require(report.check(row) == (2 if fits else 3), "unexpected worker progress")
    return report.judge(rows)


def measure(binary):
    build = identity("Rattle", binary)
    for mode, limit in CASES:
        if mode != "tight_stream":
            upload(binary, limit)
    rows = []
    for block, mode, limit in schedule():
        trial = run.trial(binary, 1, mode, pending_bytes=limit)
        report.require(identity("Rattle", binary) == build, "changed binary")
        row = dict(block=block, builds=build, **trial)
        rows.append(row)
        print(json.dumps(row), flush=True)
    replay(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions")
    measure(args.binary.resolve(strict=True))
