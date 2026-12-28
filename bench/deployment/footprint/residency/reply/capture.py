"""Join the two private timing streams after every client has disconnected."""
from pathlib import Path
import json
import os
import resource
import sys

from ..progress.capture import PEERS, WAVES, artifacts, baseline, driver, limit, schedule, traffic, turnover
from ..report import require


def join(row, raw, stamps):
    before, _, go, done, _, sampled = row["sample_times"]
    ports = raw["ports"]
    require(len(ports) == len(set(ports)) == PEERS, "client identity")
    require(len(stamps) == 3 * (1 + PEERS * (WAVES + 2)), "send count")
    # First reply is the seeding PUT, on its own connection, before warmup.
    require(0 < stamps[1] <= stamps[2] < before, "seed")
    peers = {p: [] for p in ports}
    for i in range(3, len(stamps), 3):
        key, start, stop = stamps[i:i+3]
        require(key in peers and 0 < start <= stop, "unmatched call")
        calls = peers[key]
        require(not calls or calls[-1][1] <= start, "send overlap on one socket")
        calls.append((start, stop))
    for calls in peers.values():
        require(len(calls) == WAVES + 2 and calls[0][0] <= before and calls[-1][0] >= sampled,
                "incomplete connection")
    # Client and server may observe a different order of completions across
    # sockets. Only correlate requests on the same persistent connection.
    records = []
    lo, hi = 0, done - go - row["wall_ns"]
    for n, (clients, reads) in enumerate(zip(raw["waves"], raw["status_ns"], strict=True), 1):
        wave = []
        for port, (write, sent, checked), read in zip(ports, clients, reads, strict=True):
            a, b = peers[port][n]
            start, stop = a - go, b - go
            require(write <= sent <= read <= checked and start >= 0, "client ordering")
            lo, hi = max(lo, start - read), min(hi, start - write)
            wave.append((write, start, stop, read, checked))
        records.append(wave)
    require(len(records) == WAVES and lo <= hi, "incompatible clocks")
    row["sample_times"] = [t - before for t in row["sample_times"]]
    row["origin"] = [lo, hi]
    row["records"] = records


def launch(root, arm, pins):
    with limit.host(root / arm, "stock", True) as (proc, settings):
        ids = baseline.identity(proc.pid)
        require(len(ids) == 1 and baseline.digest(Path(f"/proc/{proc.pid}/exe")) == pins["stock/Probe"],
                "server identity")
        turnover.repeated.seed(baseline.PORT, bytes(range(3)))
        row, raw = traffic(root, proc, ids)
        proc.stdin.write("sends\n")
        proc.stdin.flush()
        join(row, raw, list(map(int, baseline.run.line(proc).split(","))))
        row["config"] = settings
        return row


def capture(root, output):
    require(__debug__ and os.sched_getaffinity(0) == driver.paced.SERVER, "reserve server CPUs 0-3")
    require(os.getenv("DOTNET_PROCESSOR_COUNT") == "4" and not any(
        s.upper().startswith(("DOTNET_GC", "COMPLUS_GC", "DOTNET_EVENTPIPE")) for s in os.environ),
        "unexpected environment")
    pins = artifacts(root)
    with output.open("x") as log:
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            row = launch(root, arm, pins)
            print(json.dumps(dict(row, batch=batch, arm=arm), separators=(",", ":")), file=log, flush=True)
    require(pins == artifacts(root), "changed artifacts")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
