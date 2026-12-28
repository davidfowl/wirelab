"""Hold each post-EOF connect until the original requests and the waiter finish."""
from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
from threading import Lock
from time import monotonic_ns, sleep
from unittest.mock import patch

from tests.library import idle_slots
from . import client_process as study, public
from .. import dispatch, split
from ..gates import require


def held(port, slots, *, trace, split):
    require(slots == 8 and split and trace.get("measure_reuse"), "wrong schedule")
    connect = idle_slots.Client
    count = 0
    lock = Lock()
    trace["replacements"] = []

    def original_done():
        # These lists only grow. The original client appends verified
        # before reading EOF and calling this constructor again.
        return ("received" in trace["waiter"] and
                all(len(c.get("verified", ())) == 40 for c in trace["clients"]))

    def client(address):
        nonlocal count
        with lock:
            count += 1
            number = count
        if number <= slots:
            return connect(address)
        if number == slots + 1:
            require("start" in trace["waiter"], "replacement before waiter")
            return connect(address)
        ready = monotonic_ns()
        while not original_done():
            if monotonic_ns() - ready >= 16_000_000_000:
                raise TimeoutError("original wave incomplete")
            sleep(.001)
        attempt = monotonic_ns()
        peer = connect(address)
        with lock:
            trace["replacements"].append([peer.peer.getsockname()[1], ready, attempt])
        return peer

    with patch.object(idle_slots, "Client", client):
        return study.BUSY(port, slots, trace=trace, split=split)


def outcomes(row):
    trace = row["trace"]
    parts = dispatch.path(trace)
    require(dispatch.LIMIT == idle_slots.LIMIT * 1e9 and row["passed"] is (parts["elapsed"] < dispatch.LIMIT)
            and round(row["waiter_ms"] * dispatch.MS) == parts["elapsed"], "deadline")
    clients = trace["clients"]
    received = trace["waiter"]["received"]
    barrier = max(received, *(c["verified"][-1] for c in clients))
    replacements = {port: (ready, attempt) for port, ready, attempt in trace["replacements"]}
    closing = [c for c in clients if c.get("announced")]
    require(len(replacements) == len(trace["replacements"]) == len(closing), "replacement count")
    for client in closing:
        (i, port), = client["reconnected"]
        ready, attempt = replacements.pop(port)
        require(i == 40 and client["verified"][-1] <= ready <= attempt <= client["replies"][-1]
                and barrier <= attempt, "premature reconnect")
    stayed = all(c["sleep"][-1][1] >= received for c in clients if not c.get("announced"))
    return len(closing), stayed, parts


def order(reverse):
    return ("4", "2", "1") if reverse else ("1", "2", "4")


def capture(binary, path, reverse):
    with public.hosts(binary.resolve(), study.PIN) as apps, gzip.open(path, "xt") as out:
        for n in order(reverse):
            row = dict(name=n, sha256=study.PIN)
            with patch.object(idle_slots, "busy", held):
                try:
                    row.update(split.trial(apps[n], True, analyze=lambda trace: {"trace": trace}))
                except (AssertionError, RuntimeError, ValueError, OSError) as error:
                    row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
            print(n, row.get("waiter_ms"), row.get("failure", ""), flush=True)


def accepted(count, stayed, on_time):
    return count == 1 and stayed and on_time


def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, n in zip(stream, order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["sha256"]) == (n, study.PIN)
                    and min(row[k] for k in ("client_cpu_ms", "server_cpu_ms", "peak_kib")) > 0,
                    "launch or order")
            count, stayed, parts = outcomes(row)
            failed |= not accepted(count, stayed, row["passed"])
            print(n, count, stayed, round(row["waiter_ms"], 3),
                  round((parts["elapsed"] - parts["tail"]) / dispatch.MS, 3),
                  round(parts["tail"] / dispatch.MS, 3), round(row["server_cpu_ms"], 3),
                  round(row["client_cpu_ms"], 3), row["peak_kib"])
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, args.path, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
