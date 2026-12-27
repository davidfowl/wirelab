"""Repeat the held-upload comparison with separately identified native collectors."""
import argparse
from pathlib import Path
from statistics import median

from bench.soak import run
from .. import pairs
from ..progress import capture, overlap, replay
from ..report import read, require
from ..room.eight.refund.interval import listener
from ..room.eight.refund.parked import capture as credit
from ..room.replay import data

HERE = Path(__file__).parent
ARMS = ("ordinary", "fit")
REFUND = ("fit", "refund")
ACCEPTED = ("refund", "accepted")


def record(folder, apps, arms=ARMS):
    pins = {arm: credit.pins("Rattle", app)[0] for arm, app in apps.items()}
    require(len(set(pins.values())) == 2, "same executable")
    require(run.WORKERS == 64 and listener.SLOTS == 8 and listener.WAVES == 3, "workload")
    listener.payloads()
    listener.payloads(1)
    folder.mkdir()
    status = 0
    for pair, arm, reverse in pairs.plan(arms):
        path = folder / f"{pair}-{arm}"
        print(path.name, flush=True)
        # Neither executable includes the experimental guarded worker.
        status |= capture.series(path, apps[arm], "ordinary", reverse, "held")
        listener.verify(path, pins[arm], reverse)
    return status


def verify(folder, pins, arms=ARMS):
    require(set(pins) == set(arms) and len(set(pins.values())) == 2, "distinct builds")
    for row in pairs.verify(folder, arms, pins):
        arm, work = row["arm"], row["work"]
        path = folder / f"{row['pair']}-{arm}"
        attempts, samples, waves = data(path)
        [attempt] = [a for a in attempts if a["work"] == work]
        servers = list(replay.events(path / f"{work}-server.txt", pins[arm]))
        clients = list(read(path, f"{work}-client.csv"))
        gets = replay.join(clients, servers, [s for s in samples if s["work"] == work], attempt)
        split = overlap.correlate(gets, list(read(path, f"{work}-windows.csv")),
                                  list(read(path, f"{work}-bodies.csv")), servers,
                                  [w for w in waves if w["work"] == work], attempt, mode="held")
        require(split["overlap"] == len(gets) and all(r["active"] == 6 for r in gets), "six pauses")
        yield dict(row, gets=len(gets), scheduling_us=median(g["before_write"] for g in gets) / 1e3,
                   dispatch_us=median(g["to_dispatch"] for g in gets) / 1e3,
                   send_us=median(g["to_send"] for g in gets) / 1e3,
                   receive_us=median(g["to_header"] for g in gets) / 1e3,
                   total_us=median(g["from_trigger"] for g in gets) / 1e3,
                   helper_cpu_ns=split["helper_cpu_ns"], helper_queued_ns=split["helper_queued_ns"])


def summary(rows, arms=ARMS):
    for work in ("fixed", "chunks"):
        for arm in arms:
            group = [r for r in rows if r["work"] == work and r["arm"] == arm]
            print(work, arm)
            for key in ("served", "errors", "gets", "cold_miss", "over_plan", "over64"):
                print(key, sum(r[key] for r in group), end=" ")
            print()
            for key in ("quiet", "growth", "peak", "cpu_us", "p99_ms", "scheduling_us",
                        "dispatch_us", "send_us", "receive_us", "total_us", "driver_ns",
                        "queued_ns", "helper_cpu_ns", "helper_queued_ns"):
                print(key, median(r[key] for r in group), end=" ")
            print()
    for key in ("quiet", "growth", "peak", "cpu_us", "p99_ms"):
        paired = {(r["pair"], r["work"], r["arm"]): r[key] for r in rows}
        deltas = [paired[n, work, arms[1]] - paired[n, work, arms[0]]
                  for n in range(1, 5) for work in ("fixed", "chunks")]
        print(key, "lower", sum(x < 0 for x in deltas), "tied", deltas.count(0),
              "higher", sum(x > 0 for x in deltas))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    arms_group = parser.add_mutually_exclusive_group()
    arms_group.add_argument("--refund", action="store_true", help="compare fit and fit with last refund")
    arms_group.add_argument("--accepted", action="store_true", help="compare refund and fixed-body growth")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--capture", nargs=2, type=Path, metavar=("FIRST", "SECOND"))
    group.add_argument("--hashes", nargs=2, metavar=("FIRST", "SECOND"))
    args = parser.parse_args()
    arms = ACCEPTED if args.accepted else REFUND if args.refund else ARMS
    archive = HERE if arms == ARMS else HERE / arms[1]
    folder = args.folder or archive / "held"
    status = 0
    if args.capture:
        require(args.folder is not None, "supply a new capture directory")
        apps = dict(zip(arms, args.capture, strict=True))
        hashes = [credit.pins("Rattle", app)[0] for app in apps.values()]
        status = record(folder, apps, arms)
    elif folder.resolve() == (archive / "held").resolve():
        require(args.hashes is None, "archive pins")
        hashes = (archive / "sha256").read_text().split()
    elif args.hashes:
        hashes = args.hashes
    else:
        parser.error("supply both binary hashes for a separate replay")
    summary(list(verify(folder, dict(zip(arms, hashes, strict=True)), arms)), arms)
    raise SystemExit(status)
