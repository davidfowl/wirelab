"""A new process per stall. Keep and drain late trials before failing the run."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, sleep

from tests.library import slow_replies as base
from ..progress import sample
from .build import PIN

PORT = 18198
# Each arm occupies each position twice. Each ordered adjacency occurs twice.
ARMS = ("ordinary", "split", "trace", "splitTrace")
# An identical-binary control. /large and /item1 end in odd octets.
KEYS = ("common", "apart", "commonTrace", "apartTrace")
ORDER = ("0132", "1203", "2310", "3021", "3021", "2310", "1203", "0132")
TARGET = 10**9


def schedule(arms=ARMS):
    for n, order in enumerate(ORDER, 1):
        for i in order:
            yield n, arms[int(i)]


def on_time(row):
    return row["end"] - row["start"] < TARGET


def digest(binary):
    return hashlib.sha256(binary.read_bytes()).hexdigest()


def pss(pid):
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith("Pss:"):
            return int(line.split()[1])
    raise RuntimeError("PSS unavailable")


def trial(binary, arm, n, immediate):
    row = dict(pin=PIN, binary=digest(binary), arm=arm, round=n, cpus=sorted(os.sched_getaffinity(0)),
               hz=os.sysconf("SC_CLK_TCK"), drained=False)
    key = b"/small"
    if arm in KEYS:
        key = b"/item1" if arm.startswith("common") else b"/item2"
        row["key"] = key.decode("ascii")
    with TemporaryFile() as log, ExitStack() as stack:
        proc = stack.enter_context(base.server([str(binary), str(PORT)], PORT, stderr=log))
        with base.connect(PORT) as writer:
            base.exchange(writer, b"PUT", b"/large", base.LARGE, 201, b"")
            base.exchange(writer, b"PUT", key, base.SMALL, 201, b"")
        peers = [stack.enter_context(base.connect(PORT, 4096)) for _ in range(5 * base.WORKERS // 2)]
        row["before_kib"] = pss(proc.pid)
        ticks = sample(proc.pid)
        row["burst"] = now()
        try:
            for peer in peers:
                peer.sendall(base.request(b"GET", b"/large") + base.request(b"GET", key))
            row["last"] = now()
            if not immediate:
                sleep(base.PARTED)
            else:
                row["immediate"] = True
            row["awake"] = now()
            with base.connect(PORT) as fresh:
                row["start"] = now()
                base.exchange(fresh, b"GET", key, 200, base.SMALL)
                row["end"] = now()
            base.finish(peers)
            row.update(finish=now(), drained=True, ticks=sample(proc.pid) - ticks,
                       after_kib=pss(proc.pid))
        finally:
            stack.close()
            log.seek(0)
            row["events"] = [list(map(int, line.split())) for line in log]
            print(json.dumps(row, separators=(",", ":")), flush=True)
    if digest(binary) != row["binary"]:
        raise RuntimeError("binary changed")
    return on_time(row)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        sys.exit("requires Linux with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ARMS:
        parser.add_argument(name, type=Path)
    parser.add_argument("--immediate", action="store_true",
                        help="additional diagnostic only, omit the normal 300 ms pause")
    parser.add_argument("--keys", action="store_true",
                        help="use only the split builds, selecting the same or different mutexes")
    args = parser.parse_args()
    missed = []
    for n, arm in schedule(KEYS if args.keys else ARMS):
        binary = ("splitTrace" if arm.endswith("Trace") else "split") if args.keys else arm
        if not trial(getattr(args, binary).resolve(), arm, n, args.immediate or args.keys):
            missed.append((n, arm))
    if missed:
        sys.exit(f"missed strict one-second target: {missed}")
