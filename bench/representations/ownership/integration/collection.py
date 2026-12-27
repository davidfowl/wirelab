"""Measure managed storage at a common full collection after the timed workload."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from functools import partial
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile

from bench.library import memory
from bench.representations.storage.mixed import mixed
from ..dispatch import build
from ..dispatch.run import MIX, REPEAT, drive, pinned, run, schedule
from .meter import ORDERS

HERE = Path(__file__).resolve().parent
KEYS = ("allocated", "gen0", "gen1", "gen2", "heap", "fragmented", "committed")


def compile_pair(root):
    build.CS = (HERE / "Collection.cs.inc").read_text()
    build.build(root, "meter", ("before", "reuse"))
    (root / "reuse").rename(root / "after")


def snapshot(pid):
    return [memory(pid, "smaps_rollup", field) for field in ("Rss", "Private_Dirty")]


def measure(root, cpu):
    schedule.fields()
    run.FIXED_PATHS["retained"] = b"/retained"
    run.CASES["retained"] = b"Content-Length: 3\r\n"
    run.PORT = 19740
    server = partial(pinned, run.server, cpu)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "case", "build", "n", "signature", "warm_kib", "rss_kib",
                     "dirty_kib", "post_kib", "post_dirty_kib", *KEYS])
    signatures = {}
    with ThreadPoolExecutor(max_workers=2) as clients:
        for cycle, order in enumerate(ORDERS):
            for case in REPEAT:
                send = partial(mixed, clients=clients, drive=drive, names=MIX) if case == "mixed" else drive
                for name in order:
                    cmd = ["dotnet", root / name / "meter/Example.dll", str(run.PORT)]
                    env = dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="2")
                    with TemporaryFile() as log:
                        with server(cmd, run.PORT, env=env, stderr=log) as proc:
                            _, warm = send(case, 16)
                            initial = snapshot(proc.pid)[0]
                            replies, sig = send(case, 96)
                            before = snapshot(proc.pid)
                            drive("small", 1)
                            after = snapshot(proc.pid)
                        log.seek(0)
                        counters = list(map(int, log.read().split(b",")))
                    if (len(counters) != len(KEYS) or len(replies) != 6144 or
                            warm != sig or signatures.setdefault(case, sig) != sig):
                        raise ValueError((case, name))
                    writer.writerow([cycle, case, name, len(replies), sig, initial, *before, *after, *counters])
                    sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--server-cpu", type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.build:
        compile_pair(args.root.resolve())
    else:
        measure(args.root.resolve(), args.server_cpu)
