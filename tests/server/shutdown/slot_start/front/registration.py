"""Observe the allocations on the launcher's thread before it releases any worker."""
import argparse
from collections import Counter
import json
import subprocess
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from .placement import REPEAT, capture, checked, compare, direction
from ..run import build, instrument

ORDER = [("lift" if arm == "stock" else arm, reader) for arm, reader in REPEAT]
GROUPS = [("groups" if arm == "stock" else arm, reader) for arm, reader in REPEAT]


def counters(src, app):
    # Both brackets are synchronous. No worker can enter the application or
    # run a queued continuation until after this thread publishes the gate.
    instrument(src / "Http11/Marks.cs", [
        ("public static long Attempt,", "public static long Register, Bytes, Attempt,"),
    ])
    instrument(src / "Server.cs", [
        ("int launched = 0;", """int launched = 0;
        int registeringThread = Environment.CurrentManagedThreadId;
        long before = GC.GetAllocatedBytesForCurrentThread();
        Marks.Register = Stopwatch.GetTimestamp();"""),
        ("Marks.Pool = Stopwatch.GetTimestamp();", """Marks.Pool = Stopwatch.GetTimestamp();
            Marks.Bytes = GC.GetAllocatedBytesForCurrentThread() - before;
            if (registeringThread != Environment.CurrentManagedThreadId)
                throw new InvalidOperationException("registration switched threads");"""),
    ])
    instrument(app, [
        ("long bytes = GC.GetTotalAllocatedBytes(precise: true);", """var registration = new long[Cycles][];
            for (int i = 0; i < Cycles; i++) registration[i] = new long[2];
            long bytes = GC.GetTotalAllocatedBytes(precise: true);"""),
        ("for (int i = 0; i < Cycles; i++) Run(options, entries);", """for (int i = 0; i < Cycles; i++)
            {
                Run(options, entries);
                registration[i][0] = Marks.Pool - Marks.Register;
                registration[i][1] = Marks.Bytes;
            }"""),
        ("processAllocatedBytes = bytes,", "registration, processAllocatedBytes = bytes,"),
    ])


def samples(rows, order=ORDER):
    for row, times in checked(rows, order, phases=True):
        for t, pair in zip(times, row["registration"], strict=True):
            ns, size = pair
            if (type(ns) is not int or type(size) is not int or
                    not 0 < ns <= t["pool"] - t["setup"] or size <= 0):
                raise ValueError("invalid registration")
            t["registration_ns"], t["bytes"] = ns, size
        if sum(t["bytes"] for t in times) > row["processAllocatedBytes"]:
            raise ValueError("registration exceeds process total")
        yield row, times


def scale():
    for arm in ("async", "lift"):
        with TemporaryDirectory() as work:
            binary = build(Path(work) / arm, "Listener", arm + "-scale")
            output = subprocess.check_output(["dotnet", binary], timeout=120, text=True)
            for line in output.splitlines():
                print(json.dumps(dict(arm=arm, **json.loads(line))), flush=True)


def savings(rows):
    counts = (1, 2, 3, 8, 32, 128, 512)
    order = ((arm, count) for arm in ("async", "lift") for count in counts)
    sizes = {}
    for row, (arm, count) in zip(rows, order, strict=True):
        values = row["samples"]
        if (row["arm"] != arm or row["slots"] != count or len(values) != 5
                or any(type(x) is not int or x <= 0 for x in values)):
            raise ValueError("wrong scale group")
        sizes[arm, count] = median(values)
    return {n: (sizes["async", n] - sizes["lift", n]) / n for n in counts}


def process_totals(groups, candidate="lift"):
    # All three processes in a group completed the same number of cycles.
    # Compare whole-process counts without pretending to attribute them to
    # any particular startup step.
    for q in (1, 128):
        rows = [r for r, _ in groups if r["queued"] == q]
        for key in ("processCpuMs", "processAllocatedBytes"):
            counts = Counter()
            for i in range(0, len(rows), 3):
                block = rows[i:i + 3]
                control, = [r[key] for r in block if r["arm"] == candidate]
                a, b = [r[key] for r in block if r["arm"] == "async"]
                counts[direction(control, a, b)] += 1
            yield q, "both", key, counts


def table(groups, candidate="lift"):
    print("queue reader build | registration bytes and us, front, reply, last, reply p95 us, CPU ms, bytes")
    for q in (1, 128):
        for reader in ("overlap", "separate"):
            for arm in ("async", candidate):
                pairs = [(r, ts) for r, ts in groups if (r["queued"], r["reader"], r["arm"]) == (q, reader, arm)]

                def mid(key):
                    return median(median(t[key] for t in ts) for _, ts in pairs)

                print(q, reader, arm, mid("bytes"),
                      *(round(mid(k) / 1000, 1) for k in ("registration_ns", "front", "reply", "last")),
                      round(median(sorted(t["reply"] for t in ts)[-2] for _, ts in pairs) / 1000, 1),
                      round(median(r["processCpuMs"] / r["cycles"] for r, _ in pairs), 2),
                      round(median(r["processAllocatedBytes"] / r["cycles"] for r, _ in pairs)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", action="store_true", help="compare launcher-owned groups of eight")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", type=Path)
    mode.add_argument("--replay-scale", type=Path)
    mode.add_argument("--scale", action="store_true", help="vary slot count with no arrivals")
    args = parser.parse_args()
    if args.groups and (args.scale or args.replay_scale):
        parser.error("the scale experiment only compares explicit worker arguments")
    order = GROUPS if args.groups else ORDER
    candidate = "groups" if args.groups else "lift"
    if args.scale:
        scale()
    elif args.replay_scale:
        print("bytes saved per slot", savings(map(json.loads, args.replay_scale.read_text().splitlines())))
    elif args.replay:
        groups = list(samples(map(json.loads, args.replay.read_text().splitlines()), order))
        table(groups, candidate)
        print("queue reader event | candidate lower, higher, unclear")
        for q, reader, key, counts in (*compare(groups), *process_totals(groups, candidate)):
            print(q, reader, key, counts["later"], counts["earlier"], counts["unclear"])
    else:
        capture(order, True, registration=True)
