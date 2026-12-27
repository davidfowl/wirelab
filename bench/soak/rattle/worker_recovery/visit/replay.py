"""Check each positive native read, preserving direct and buffered alternatives."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from .probe import ARMS, HERE, exchanges
from ..report import require


def records(folder, arm):
    with (folder / f"{arm}.jsonl").open() as f:
        header = json.loads(next(f))
        require(header["buffer"] == ARMS[arm], "buffer identity")
        digest = header["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "bad digest")
        return digest, list(map(json.loads, f))


def projection(capacity, rows, cases):
    for row, (mode, n, wire, _, head) in zip(rows, cases, strict=True):
        kind, length, calls = row
        require((kind, length) == (mode, n), "case identity")
        # A single <=4096-byte chunk never has the 8192 bytes left for direct.
        size = n if kind in ("fixed", "chunk") else 0
        cursor = 0
        for offer, got in calls:
            require(type(offer) is int and type(got) is int and 0 < got <= offer, "read width")
            if offer != capacity:
                require(8192 <= offer <= 65536, "direct offer")
                require(head + 8192 <= cursor and cursor + offer <= head + size, "payload interval")
            yield capacity, head, size, cursor, offer, got
            cursor += got
        require(cursor == len(wire), "incomplete pair")


def lean(spans):
    lines = "".join(" ".join(map(str, row)) + "\n" for row in spans)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Visit.lean"],
                                     input=lines, text=True)
    wanted = sum(row[-1] for row in spans), sum(row[0] != row[-2] for row in spans)
    require(tuple(map(int, output.split())) == wanted, "Lean projection")
    return wanted


def verify(folder=HERE):
    cases = exchanges()
    pins, totals = {}, {}
    spans = []
    for arm, capacity in ARMS.items():
        pins[arm], rows = records(folder, arm)
        actual = list(projection(capacity, rows, cases))
        spans.extend(actual)
        reads = Counter()
        for kind, length, calls in rows:
            reads[kind] += len(calls)
        totals[arm] = {
            "reads": dict(reads), "pairs": len(rows),
            "bytes": sum(r[-1] for r in actual), "calls": len(actual),
            "distinct": sum(r[-2] != capacity for r in actual),
        }
    require(len(set(pins.values())) == len(pins), "same build")
    lean(spans)
    return pins, totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    hashes, counts = verify(parser.parse_args().folder)
    for arm in ARMS:
        print(arm, hashes[arm], counts[arm])
