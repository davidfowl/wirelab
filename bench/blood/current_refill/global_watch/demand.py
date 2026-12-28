"""One thousand warm sockets, one hundred active, fixed aggregate limits."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
from statistics import median
import subprocess

from bench.scale.rattle_active_skew import load, rooms
from ..queue_trial import hosted
from ..share import PINS, metrics, report, require, run

PIN = "dac204796e6804d06fc379b24c6df7c520dcec51d0de614715ccc2356601f6b3"
CALENDAR = "88c320f9490f2b9c28f5574cf94923d8e846bb7bca9ced2dd2808fda8660391c"
QUIET_TABLE = "c2d5eabeddc897f6cb2971a0bac0f1bf6b25e9bf849809de38fa55e5fd21c2a6"
DRIVER = "1c55da504375737214d3c688dc53466a2a9a384b4d2aa7d455027168b20c0fd0"
# Each tuple gives poll sets, total request workers and demand.
ORDER = [(0, 0, "single"), (1, 8, "single")] + [
    (count, workers, shape) for workers in (4, 8) for count in (2, 4)
    for shape in ("single", "spread")]


def plan(reverse=False):
    # All ten positions once per arm over both orders.
    steps = [(i + 1, *ORDER[(i + offset) % 10]) for i in range(5)
             for offset in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5)]
    return steps[::-1] if reverse else steps


def ownership(root, mapping, count):
    # Blood removes a full watch's listener. Identify poll sets from
    # established driver peers only. Each must hold at least 232 at width 4.
    sets = {}
    for path in (root / "fdinfo").iterdir():
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            continue
        for line in lines:
            if not line.startswith("tfd:"):
                continue
            fields = line.split()
            if not int(fields[3], 16) & (1 << 31):
                continue
            try:
                client = mapping.get(os.readlink(root / "fd" / fields[1]))
            except FileNotFoundError:
                continue
            if client is not None:
                sets.setdefault(int(path.name), []).append(client)
    require(len(sets) == count, "watch count")
    owners = {}
    for i, fd in enumerate(sorted(sets)):
        for client in sets[fd]:
            require(client not in owners, "duplicate owner")
            owners[client] = str(i)
    require(len(owners) == load.OPEN, "missing owner")
    return owners


def trial(binary, driver, hyper, count, workers, shape, *, fixed=False):
    if not count:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        with run.server([str(hyper), str(port)], port) as proc:
            return load.measure(proc, driver, port, 0, shape,
                                lambda pid, addr, ports: rooms.observe(pid, addr, ports, 0))

    def observe(pid, port, ports):
        root = Path("/proc") / str(pid)
        mapping = rooms.peers(root, port, set(ports))
        owners = ownership(root, mapping, count)
        return "".join(owners[p] for p in ports)

    require(not fixed or workers == 8, "fixed build needs eight workers")
    with hosted(binary, count, 1024, workers=None if fixed else workers) as (proc, port):
        return load.measure(proc, driver, port, count, shape, observe)


def identity(n, count, workers, shape):
    return dict(round=n, count=count, workers=[workers//count]*count if count else [],
                slots=[1024//count]*count if count else [], shape=shape, driver=DRIVER,
                server=PIN if count else PINS["Hyper"])


def capture(path, steps, binary, driver, hyper):
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require(os.getenv("GOMAXPROCS") == os.getenv("TOKIO_WORKER_THREADS") == "4", "runtime size")

    def verify():
        for app, digest in ((binary, PIN), (driver, DRIVER), (hyper, PINS["Hyper"])):
            require(sha256(app.read_bytes()).hexdigest() == digest, "binary changed")

    verify()
    with path.open("x") as stream:
        for step in steps:
            row = identity(*step)
            try:
                row.update(trial(binary, driver, hyper, *step[1:]))
            except (OSError, AssertionError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                row.update(failure=repr(exc))
            print(json.dumps(row), file=stream, flush=True)
            print(*step, row.get("failure", "ok"), flush=True)
    verify()


def validate(row, n, count, shape):
    require("failure" not in row, row.get("failure", "trial"))
    owners = row["owners"]
    require(row["selected"] == load.select_indices(owners, count, shape), "assignment")
    require(row["end_map"] == sha256(owners.encode()).hexdigest(), "ownership changed")
    require(row["reused"] == load.OPEN, "reuse")
    result = row["result"]
    require(result["status"] == "ok", "incomplete")
    report.check(dict(server="Blood" if count else "Hyper", round=n, clients=load.HOT, **result))
    return metrics(result)


def read(lines, steps):
    groups = defaultdict(dict)
    require(load.DRIVER == DRIVER and (load.OPEN, load.HOT, load.WAVES) == (1000, 100, 20), "driver")
    for line, step in zip(lines, steps, strict=True):
        n, count, workers, shape = step
        row = json.loads(line)
        require(all(row[k] == v for k, v in identity(*step).items()), "configuration")
        groups[count, workers, shape][n] = validate(row, n, count, shape)
    return groups


def compare(groups):
    winners = {(count, workers) for count, workers, _ in ORDER if count > 1}
    hyper = groups[ORDER[0]]
    print("watches workers shape rate cpu_us cores dispatch_ms exchange_ms release_ms peak_KiB end_KiB wins ratio")
    for arm in ORDER:
        runs = groups[arm]
        require(set(runs) == set(hyper) == set(range(1, 6)), "incomplete order")
        values = list(map(median, zip(*runs.values())))
        ratios = [runs[i][0] / hyper[i][0] for i in runs]
        wins = sum(x > 1 for x in ratios)
        if wins < 3 or values[0] <= median(r[0] for r in hyper.values()):
            winners.discard(arm[:2])
        print(*arm, *(round(v, 3) for v in values), wins, round(median(ratios), 4))
    return winners


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=3, metavar=("BLOOD", "DRIVER", "HYPER"))
    p.add_argument("--reverse", action="store_true")
    variant = p.add_mutually_exclusive_group()
    variant.add_argument("--calendar", action="store_true", help="use worker-local dates on the grouped sweep")
    variant.add_argument("--quiet-table", action="store_true", help="use the pinned candidate-count sweep")
    p.add_argument("--pair", type=Path)
    args = p.parse_args()
    if args.quiet_table or args.calendar:
        from . import snapshot
        PIN = CALENDAR if args.calendar else QUIET_TABLE
        trial = snapshot.trial
    if args.pair and (args.capture or args.reverse):
        p.error("pair needs the original and reverse archives in order")
    steps = plan(args.reverse)
    if args.capture:
        capture(args.file, steps, *(x.resolve() for x in args.capture))
    winners = compare(read(args.file.read_text().splitlines(), steps))
    if args.pair:
        winners &= compare(read(args.pair.read_text().splitlines(), plan(True)))
    print("both shapes", sorted(winners))
    raise SystemExit(int(not winners))
