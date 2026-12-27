"""Replay the mapping, grant and burst observations against the very same executables."""
import argparse
from pathlib import Path

from . import maps
from ..allocation.measure import EXTRA, measure
from ..burst.replay import replay
from ..report import read, require
from ..room.eight.refund.parked import capture as credit, replay as parked

ORDER = maps.ARMS + maps.ARMS[::-1]


def grants(folder, pins):
    proof = parked.projected()
    schedule = [(count, first) for count in (4, 1) for first in ("fixed", "chunks")]
    for name, digest in pins.items():
        rows = parked.records(folder / f"{name}-credit.jsonl")
        for row, slot in zip(rows, schedule, strict=True):
            require((row["workers"], row["first"]) == slot, "grant schedule")
            require((row["name"], row["hashes"]) == ("Rattle", [digest]), "grant binary")
            credit.check(row)
            index = 4 if row["first"] == "fixed" else 6
            require(row["free"] == proof[:4] + [proof[3]] + proof[index:index + 2], "Lean grants")


def trials(attempts, samples, pins):
    results = replay(attempts, samples, order=ORDER, work_plan=EXTRA)
    require({r["build"]: r["sha256"] for r in attempts} == pins, "changed executable")
    periods = iter(samples)
    for result in results:
        rows = [next(periods) for _ in range(EXTRA[result["work"]][1])]
        for row in rows:
            require(row["threads"] == 66 and row["driver_ns"] > 0 and row["queued_ns"] >= 0,
                    "threads or scheduler")
            if row["work"] == "partial":
                require(row["prefix_bytes"] == 8 and row["free_during"] == 0, "partial grants")
                peak = row["paused_kib"], row["after_kib"]
                require(min(peak) > 0 and max(peak) == row["wave_peak_kib"], "partial peak")
            else:
                require(all(row[k] == 0 for k in ("prefix_bytes", "free_during", "paused_kib", "after_kib"))
                        and row["wave_peak_kib"] == row["rss_kib"], "unexpected partial")
        result.update(first=rows[0]["quiet_kib"], later=max(r["quiet_kib"] for r in rows[1:]),
                      ceiling=rows[0]["ceiling_kib"], steady=min(r["steady_min"] for r in rows),
                      slowest=max(r["slowest_ms"] for r in rows))
        for key in ("errors", "refused", "cut", "reset", "driver_ns", "queued_ns"):
            result[key] = sum(r[key] for r in rows)
    return results


def capture(path, apps):
    binaries = dict(zip(maps.ARMS, apps, strict=True))
    before = {name: credit.pins("Rattle", app) for name, app in binaries.items()}
    rc = measure(binaries, ORDER, path, True)
    require(before == {name: credit.pins("Rattle", app) for name, app in binaries.items()}, "changed build")
    return rc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=maps.HERE)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("ORDINARY", "CHARGED"))
    args = parser.parse_args()
    work = args.folder / "work"
    if args.capture:
        raise SystemExit(capture(work, args.capture))
    pins = {arm: maps.verify(args.folder / f"{arm}.jsonl", charged=(arm == "charged")) for arm in maps.ARMS}
    grants(args.folder, pins)
    results = trials(list(read(work, "attempts.csv")), list(read(work, "samples.csv")), pins)
    print(*results[0])
    for record in results:
        print(*record.values())
