"""Matched GET counts and different connection counts. No forced collections."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time

from ... import run
from .. import capture, report
from ..native.natural.capture import WIDTH, clients, get
from ..report import require

HERE = Path(__file__).resolve().parent
ARMS = ("stock", "clear")  # clear is the direct handoff in this experiment.
FILES = ("Http11.dll", "Store.dll", "Store.runtimeconfig.json")
SLOTS, WAVES = 1024, 500


def schedule():
    cases = [(groups, arm) for groups in (1, WAVES) for arm in ARMS]
    for batch, order in enumerate((cases, reversed(cases)), 1):
        for groups, arm in order:
            yield batch, groups, arm


def pins(root):
    return {f"{a}/host/{f}": sha256((root / a / "host" / f).read_bytes()).hexdigest()
            for a in ARMS for f in FILES}


def barrier(proc):
    capture.wait(proc, 1)
    time.sleep(.25)
    before = run.sample(proc.pid, run.PORT)
    gc = run.counters(proc, "sample")
    after = run.sample(proc.pid, run.PORT)
    run.check(before, 0)
    run.check(after, 0)
    return dict(before=before, gc=gc, after=after)


def measure(root, batch, groups, arm):
    host = root / arm / "host/Store.dll"
    with run.port_lock(run.PORT), run.child(["dotnet", host, str(run.PORT), str(SLOTS)]) as proc:
        require(run.line(proc) == "started", "startup")
        # Identical warmup in each fresh process. Includes the only setup PUT.
        warm = capture.traffic(proc, WIDTH, WAVES)
        run.counters(proc, "sample")  # Prime the diagnostic command path.
        idle = barrier(proc)
        start = barrier(proc)
        checked = 0
        for i in range(groups):
            with clients() as peers:
                checked += get(peers, WAVES // groups)
                if i == 0:
                    peak = run.sample(proc.pid, run.PORT)
                    run.check(peak, WIDTH)
        end = barrier(proc)
        proc.stdin.write("stop\n")
        proc.stdin.flush()
        require(run.line(proc) == "stopped", "drain")
        proc.stdin.close()
        require(proc.wait(timeout=capture.boundary.TIMEOUT) == 0, "host exit")
    return dict(batch=batch, groups=groups, arm=arm, slots=SLOTS, peers=WIDTH,
                warm=warm, checked=checked, peak=peak, idle=idle, start=start, end=end)


def collect(root):
    require(__debug__ and len(os.sched_getaffinity(0)) == 4 and os.getenv("DOTNET_PROCESSOR_COUNT") == "4",
            "require assertions and four processors")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ),
            "unset GC overrides")
    identity = pins(root)
    with (root / "allocations.jsonl").open("x") as out:
        print(json.dumps(identity), file=out, flush=True)
        for case in schedule():
            print(*case, flush=True)
            print(json.dumps(measure(root, *case), separators=(",", ":")), file=out, flush=True)
    require(identity == pins(root), "changed allocation host")


def validate(identity, rows, heap=None):
    require(set(identity) == {f"{a}/host/{f}" for a in ARMS for f in FILES} and
            all(re.fullmatch("[0-9a-f]{64}", h) for h in identity.values()), "manifest")
    for f in FILES:
        require((identity["stock/host/" + f] != identity["clear/host/" + f]) == (f == "Http11.dll"),
                "only the library should differ")
    if heap is not None:
        require(all(heap[k] == v for k, v in identity.items()), "different heap host")
    for row, case in zip(rows, schedule(), strict=True):
        require((row["batch"], row["groups"], row["arm"]) == case and
                row["slots"] == SLOTS and row["peers"] == WIDTH, "workload")
        for load in (row["warm"], row):
            require(load["checked"] == WIDTH * WAVES, "GET count")
            run.check(load["peak"], WIDTH)
        last = [0] * 4
        for phase in ("idle", "start", "end"):
            s = row[phase]
            run.check(s["before"], 0)
            run.check(s["after"], 0)
            values = [s["gc"]["allocated"], *s["gc"]["collections"]]
            require(len(values) == 4 and all(type(v) is int and v >= old for v, old in zip(values, last))
                    and values[1] >= values[2] >= values[3], "counter sequence")
            last = values
        require(delta(row) > 0, "no measured allocations")


def delta(row, before="start", after="end"):
    return row[after]["gc"]["allocated"] - row[before]["gc"]["allocated"]


def per_connection(rows, batch, arm):
    values = {r["groups"]: delta(r) for r in rows if r["batch"] == batch and r["arm"] == arm}
    return (values[WAVES] - values[1]) / (WIDTH * (WAVES - 1))


def replay(root):
    with (root / "allocations.jsonl").open() as stream:
        identity = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    heap = report.read(root)[0] if (root / "heap.jsonl").exists() else None
    validate(identity, rows, heap)
    if root != HERE:
        require(identity == pins(root), "different live host")
    # The idle delta shows observer costs. Do not subtract an unrelated interval.
    print("batch arm connections idle bytes, measured bytes, bytes/GET, GC deltas")
    for r in rows:
        gc = [r[k]["gc"]["collections"] for k in ("start", "end")]
        print(r["batch"], r["arm"], r["groups"] * WIDTH, delta(r, "idle", "start"),
              delta(r), round(delta(r) / r["checked"], 2), [b - a for a, b in zip(*gc)])
    print("batch, estimated bytes per extra connection, stock / direct / difference")
    for batch in (1, 2):
        a, b = (per_connection(rows, batch, arm) for arm in ARMS)
        print(batch, round(a, 2), round(b, 2), round(b - a, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("root", type=Path, nargs="?", default=HERE)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.capture:
        os.umask(0o077)
        collect(root)
    replay(root)
