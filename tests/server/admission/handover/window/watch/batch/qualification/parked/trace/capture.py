"""Observe classified reuse attempts in a separate native diagnostic."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns, process_time_ns, sleep
from unittest.mock import patch

from bench.library import memory, process_clock
from tests.server.admission.handover.clock.replay import require
from tests.server.admission.handover.run import drive, listener, percentile
from tests.server.admission.handover.window.gap.identity import capture, cost
from tests.server.admission.handover.window.watch.run import COUNT

# Keep the ordinary client behavior in return, crowded and cost. The two
# controls distinguish a late scheduled return from a suspended client.
WAVES = {"return": (350, 0), "paused": (350, 600), "planned": (950, 0)}
CASES = (*WAVES, "crowded", "cost")


def wave(port, case):
    delay, pause = WAVES[case]
    row = dict(delay_ms=delay, hold_ms=pause, starts=[], initial=[])
    attempt = capture.reuse

    def held(client, data):
        sleep(max(0, data["target_ns"] - monotonic_ns()) / 1e9)
        data["awake_ns"] = monotonic_ns()
        sleep(pause / 1000)
        attempt(client, data)

    with patch.object(capture, "reuse", held if pause else attempt):
        row["ports"] = capture.wave(port, row)
    row["passed"] = row["waiter_ok"] and "reuse_reply_ns" in row
    return row


def repeated(port, case):
    clients = []
    seconds, limit = (3, None) if case == "crowded" else (cost.LIMIT, COUNT)
    tally = asyncio.run(drive(port, 16, seconds, .05, 1, 1, trace=clients, limit=limit))
    row = {key: tally[key] for key in ("lost", "lost_new", "noticed", "announced", "cut", "done")}
    row.update(clients=clients, shortest_ms=min(tally["served"], default=None))
    if limit:
        row.update(reconnects=tally["reconnects"], last_announced=tally["last_announced"])
    for field in ("admission", "reply"):
        times = tally[field]
        row[field] = dict(count=len(times), p99_ms=percentile(times, .99), max_ms=max(times, default=None))
    return row


def sample(binary, case):
    # Crowded shares CPU 0 with the server, cost uses separate CPUs.
    os.sched_setaffinity(0, {int(case == "cost")})
    with TemporaryFile() as output:
        with listener(str(binary), output=output) as (proc, port):
            require(proc.args[-2:] == ["0", "8"], "wrong limits")
            os.sched_setaffinity(0, {0})
            clock = process_clock(proc.pid)
            before = memory(proc.pid, "smaps_rollup", "Rss")
            begin, cpu, client = monotonic_ns(), clock(), process_time_ns()
            row = wave(port, case) if case in WAVES else repeated(port, case)
            row.update(case=case, server_ns=clock() - cpu, client_ns=process_time_ns() - client,
                       elapsed_ns=monotonic_ns() - begin, before_kib=before,
                       after_kib=memory(proc.pid, "smaps_rollup", "Rss"), peak_kib=memory(proc.pid, "status", "VmHWM"))
        output.seek(0)
        row["events"] = [[kind, *map(int, rest)] for kind, *rest in (line.decode().split() for line in output)]
    if case not in WAVES:
        row["error"] = cost.verdict(row, count=COUNT) if case == "cost" else cost.violation("crowded", row)
        row["passed"] = row["error"] is None
    row["sha256"] = sha256(binary.read_bytes()).hexdigest()
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to 0,1 and enable assertions")
    failed = False
    for case in CASES:
        result = sample(args.binary.resolve(), case)
        print(json.dumps(result, separators=(",", ":")), flush=True)
        failed |= result["passed"] != (case not in ("paused", "planned"))
    raise SystemExit(int(failed))
