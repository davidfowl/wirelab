"""Keep the original 64-worker one-byte, paused and mixed comparisons."""
import argparse
from pathlib import Path

from .probe import ARMS, HERE, credit
from .replay import records
from ..allocation.measure import EXTRA, ExtraClock, measure
from ..burst.measure import compare
from ..burst.replay import replay
from ..report import read, require
from ..room.eight.refund.parked import replay as parked

ORDER = (*ARMS, *reversed(ARMS))
TINY = {"tiny": EXTRA["tiny"]}
REPEAT = ORDER + ORDER[2:] + ORDER[:2]


def capture(folder, apps, repeat=False):
    binaries = dict(zip(ARMS, apps, strict=True))
    hashes = {name: credit.pins("Rattle", path) for name, path in binaries.items()}
    if repeat:
        rc = compare(binaries, folder, order=REPEAT, work=TINY, observe=ExtraClock)
    else:
        rc = measure(binaries, ORDER, folder, True)
    require(hashes == {name: credit.pins("Rattle", path) for name, path in binaries.items()},
            "changed build")
    return rc


def verify_credit(folder, hashes):
    proof = parked.projected()
    expected = [(count, first) for count in (4, 1) for first in ("fixed", "chunks")]
    for arm in ARMS:
        rows = parked.records(folder / f"{arm}-credit.jsonl")
        for row, case in zip(rows, expected, strict=True):
            require((row["workers"], row["first"]) == case, "completion order")
            require((row["name"], row["hashes"]) == ("Rattle", [hashes[arm]]), "credit binary")
            credit.check(row)
            i = 4 if row["first"] == "fixed" else 6
            require(row["free"] == proof[:4] + [proof[3]] + proof[i:i+2], "credit projection")


def verify(attempts, samples, hashes, repeat=False):
    order, work = (REPEAT, TINY) if repeat else (ORDER, EXTRA)
    trials = replay(attempts, samples, order=order, work_plan=work)
    require({r["build"]: r["sha256"] for r in attempts} == hashes, "changed executable")
    periods = iter(samples)
    for trial in trials:
        rows = [next(periods) for _ in range(work[trial["work"]][1])]
        for r in rows:
            require(r["threads"] == 66 and r["driver_ns"] > 0 and r["queued_ns"] >= 0,
                    "worker or scheduler counts")
            if r["work"] == "partial":
                require(r["prefix_bytes"] == 8 and r["free_during"] == 0, "partial grants")
                require(min(r["paused_kib"], r["after_kib"]) > 0 and
                        r["wave_peak_kib"] == max(r["paused_kib"], r["after_kib"]), "partial peak")
            else:
                require(all(r[k] == 0 for k in ("prefix_bytes", "free_during", "paused_kib", "after_kib"))
                        and r["wave_peak_kib"] == r["rss_kib"], "unexpected partial")
        trial.update(first=rows[0]["quiet_kib"], later=max(r["quiet_kib"] for r in rows[1:]),
                     ceiling=rows[0]["ceiling_kib"], steady=min(r["steady_min"] for r in rows),
                     slowest=max(r["slowest_ms"] for r in rows))
        for k in ("refused", "cut", "reset", "errors", "driver_ns", "queued_ns"):
            trial[k] = sum(r[k] for r in rows)
    return trials


def data(folder):
    return (list(read(folder, "attempts.csv")), list(read(folder, "samples.csv")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("EIGHT", "FOUR"))
    parser.add_argument("--repeat", action="store_true", help="eight additional one-byte starts")
    args = parser.parse_args()
    if args.capture:
        raise SystemExit(capture(args.folder, args.capture, args.repeat))
    pins = {arm: records(args.folder, arm)[0] for arm in ARMS}
    verify_credit(args.folder, pins)
    results = verify(*data(args.folder / ("repeat" if args.repeat else "work")), pins, args.repeat)
    print(*results[0])
    for trial in results:
        print(*trial.values())
