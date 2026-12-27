"""Hold two live uploads across the worker's idle timeout."""
import argparse
import json
from pathlib import Path
import re
import tempfile
import time
from unittest.mock import patch

from .compare import HERE, PINS
from .trace import credit, equal, require, worker_events


def expired(folder):
    # Count only complete worker timeout results. strace can still be writing.
    return sum(len(re.findall(r"epoll_wait\(.*?, 1, 500\)\s+= 0 <", f.read_text()))
               for f in folder.glob("calls.*"))


def trial(binary, first):
    pin, = credit.pins("Rattle", binary)
    available = credit.available
    readings = 0
    counts = []
    held = []
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        command = ["strace", "--kill-on-exit", "-qq", "-ff", "-T", "-o", str(folder / "calls"),
                   "-e", "trace=epoll_wait", str(binary.resolve())]

        def hold(peer):
            nonlocal readings
            amount = available(peer)
            readings += 1
            # Both prefixes sent, spare request refused and charge still held.
            if readings == 4:
                held.append(amount)
                equal(amount, 0, "credit before pause")
                counts.append(expired(folder))
                time.sleep(1.1)
                counts.append(expired(folder))
                held.append(available(peer))
                equal(held[-1], 0, "credit after pause")
            return amount

        with patch.object(credit, "available", hold):
            row = credit.trial(command, 1, first)
        events = worker_events(folder)
    equal(credit.pins("Rattle", binary), [pin], "changed executable")
    # credit.trial observed the tracer PID. Discard all timing from this check.
    return dict(pin=pin, counts=counts, held=held, events=events,
                **{k: row[k] for k in ("first", "free", "sums", "drained")})


def check(row, first, pin):
    equal(row["pin"], pin, "candidate")
    equal(row["first"], first, "completion order")
    equal(row["free"], credit.expected(first), "credit schedule")
    equal(row["sums"], {k: v.decode() for k, v in credit.SUM.items()}, "checksums")
    require(row["drained"] is True, "shutdown")
    equal(row["held"], [0, 0], "credit across pause")
    equal(row["counts"], [0, 1], "timeout across pause")
    events = row["events"]
    equal(events.count(["wait", 500, 0]), 1, "single expiration")
    index = events.index(["wait", 500, 0])
    require(index > 0 and events[index+1:index+2] == [["wait", -1, 1]], "indefinite wait")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        digest, = credit.pins("Rattle", args.capture)
        for first in credit.SIZES:
            result = trial(args.capture, first)
            print(json.dumps(result, separators=(",", ":")), flush=True)
            check(result, first, digest)
    else:
        with (HERE / "parked.jsonl").open() as stream:
            for first, line in zip(credit.SIZES, stream, strict=True):
                check(json.loads(line), first, PINS["idle"])
