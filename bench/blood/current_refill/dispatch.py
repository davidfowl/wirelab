"""How much of the one second is available before the first complete request boundary?"""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from . import edge, spacing, split
from .gates import require

PINS = dict(spaced=spacing.PINS["spaced"], longer="8aea94a65a4424e506ed27662bfd30de24155cd13820d79336f57ad51b13ba5d")
LIMIT = 1_000_000_000
MS = split.MS
EDGE = dict(spaced=PINS["spaced"], edge=edge.PINS["edge"])


def candidate(name, room):
    text = spacing.candidate(room)
    if name == "longer":
        return spacing.seat.change(text, "priv const QUICK_NS: u64 = 50000",
                                   "priv const QUICK_NS: u64 = 100000")
    return text


def path(trace):
    split.progress(trace)
    require(split.idle_slots.BUSY_ROUNDS == 40 and split.idle_slots.BUSY_PAUSE_MS == 30,
            "changed split workload")
    t = trace["waiter"]
    c = min(trace["clients"], key=lambda client: client["sends"][-1])
    sends = c["sends"]
    # Ignore the sleep after the final request. Account to the attempted
    # suffix, even if the entire write has yet to reach the listener.
    head_start = t["start"] - sends[1]
    send = sum(c["sent"][i] - sends[i+1] for i in range(39))
    reply = sum(c["verified"][i] - c["sent"][i] for i in range(39))
    sleeps = sum(b - a for a, b in c["sleep"][:39])
    rest = sends[-1] - sends[1] - send - reply - sleeps
    excess = sleeps - 39 * 30 * MS
    tail = t["received"] - sends[-1]
    require(min(send, reply, rest, excess, tail) >= 0, "time partition")
    floor = min(client["sends"][1] - t["start"] + sum(b - a for a, b in client["sleep"][:39])
                for client in trace["clients"])
    return dict(head_start=head_start, send=send, reply=reply, excess=excess, rest=rest,
                tail=tail, elapsed=t["received"] - t["start"], floor=floor)


def order(reverse, pins):
    arms = tuple(pins)
    if reverse:
        arms = arms[::-1]
    for traced in (False, True):
        for name in arms + arms[::-1]:
            yield name, traced


def capture(folder, file, reverse, pins=PINS):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    with gzip.open(file, "xt") as stream:
        for name, traced in order(reverse, pins):
            app = folder/name
            require(sha256(app.read_bytes()).hexdigest() == pins[name], "wrong executable")
            row = split.trial(app, traced, analyze=lambda trace: {"trace": trace})
            require(sha256(app.read_bytes()).hexdigest() == pins[name], "changed executable")
            print(json.dumps(dict(name=name, sha256=pins[name], **row)), file=stream, flush=True)


def replay(file, reverse, pins=PINS):
    failed = False
    inputs = []
    with gzip.open(file, "rt") as stream:
        for line, (name, traced) in zip(stream, order(reverse, pins), strict=True):
            row = json.loads(line)
            require((row["name"], row["sha256"], "trace" in row) == (name, pins[name], traced),
                    "wrong arm")
            require(split.idle_slots.LIMIT * 1e9 == LIMIT and min(row[k] for k in (
                "client_cpu_ms", "server_cpu_ms", "peak_kib", "waiter_ms")) > 0, "measurements")
            elapsed = round(row["waiter_ms"] * MS)
            require(row["passed"] is (elapsed < LIMIT), "deadline")
            failed |= not row["passed"]
            values = {}
            if traced:
                values = path(row["trace"])
                require(values["elapsed"] == elapsed, "waiter clock")
                inputs.append(",".join(map(str, values.values())))
            print(name, *(round(row[k], 3) for k in ("waiter_ms", "server_cpu_ms", "client_cpu_ms")),
                  row["peak_kib"], *(round(v / MS, 3) for v in values.values()))
    subprocess.run(["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Dispatch.lean"),
                    *inputs], check=True)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--build", action="store_true")
    kind.add_argument("--edge", action="store_true", help="compare polling with the original spacing variant")
    args = parser.parse_args()
    if args.build:
        spacing.build_variants(args.file.resolve(), PINS, candidate)
    else:
        pins = EDGE if args.edge else PINS
        if args.capture:
            capture(args.capture.resolve(), args.file, args.reverse, pins)
        raise SystemExit(replay(args.file, args.reverse, pins))
