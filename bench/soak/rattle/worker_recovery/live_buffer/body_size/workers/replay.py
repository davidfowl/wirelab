"""Reconcile admission counts at each quiet reading with checked client traffic."""
import argparse
import csv
from pathlib import Path
import subprocess

from bench.soak import run
from ....report import read, require
from ....resident.measure import WAVES
from ....workers.replay import change
from ...capture import ROUNDS, SLOTS
from ..compare import SIZES, compare, plan
from .capture import COUNT, HEADER, KINDS

HERE = Path(__file__).parent


def snapshots(path):
    with path.open() as stream:
        rows = csv.reader(stream)
        require(next(rows, None) == HEADER, "counter columns")
        for label, start, period, outside, sent, received, kind, *values in rows:
            require(len(values) == COUNT and all(s.isdecimal() for s in values), "worker values")
            yield ((label, int(start), int(period), kind), (int(outside), int(sent), int(received)),
                   tuple(map(int, values)))


def roles(uploads, echoes, probes, active):
    require(sum(uploads) == SLOTS * WAVES, "upload total")
    require(sum(echoes) == (SLOTS + run.STEADY) * WAVES, "echo total")
    steady = set()
    for i, (u, g) in enumerate(zip(uploads, echoes, strict=True)):
        if not u and g == WAVES:
            steady.add(i)
        else:
            require(u <= WAVES and u == g, "wrong successor count")
    require(len(steady) == run.STEADY, "steady connections")
    # All active polls and probe requests share one socket, distinct
    # from the upload and steady lanes. Quiet probes may use any slot.
    require(any(n >= active and not uploads[i] and not echoes[i]
                for i, n in enumerate(probes)), "missing persistent probe")
    return steady


def verify_roles(cases):
    answers = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Roles.lean",
         *(f"{u},{e}" for u, e, _ in cases)], text=True, timeout=90)
    labels = [s for s in answers.splitlines() if s in ("steady", "other", "invalid")]
    require(labels == ["steady" if s else "other" for _, _, s in cases], "Lean role mismatch")


def quiet_window(finish, sent, outside, period):
    # run.quiet starts after the last wave. Exclude the one successful
    # startup query. Each quiet poll waits .3 s and the loop waits at
    # least 2 s in all, including any time spent making those requests.
    polls = outside - int(period == 0)
    require(polls >= 1 and sent - finish >= max(2_000_000_000, 300_000_000 * polls),
            "snapshot before quiet")


def replay(folder, digest):
    results = compare(folder, digest)
    raw = {label: {file: list(read(folder / label, file + ".csv"))
                   for file in ("samples", "waves", "uploads")} for label in SIZES}
    data = snapshots(folder / "workers.csv")
    cases = []
    previous = 0
    for label, start in plan():
        prior = [(0,) * COUNT] * len(KINDS)
        periods = []
        for period in range(ROUNDS):
            def matching(name):
                return [r for r in raw[label][name] if (r["start"], r["period"]) == (start, period)]

            sample, = matching("samples")
            current, marks = [], []
            for kind in KINDS:
                key, stamp, counters = next(data, (None, None, None))
                require(key == (label, start, period, kind), "snapshot identity")
                current.append(counters)
                marks.append(stamp)
            require(len(set(marks)) == 1, "mixed snapshots")
            outside, sent, received = marks[0]
            waves = matching("waves")
            require(previous < min(u["connect"] for u in matching("uploads"))
                    and waves[-1]["finish"] < sent <= received, "quiet clock")
            quiet_window(waves[-1]["finish"], sent, outside, period)
            previous = received
            # Each wave sends /free twice, /paused once plus its poll loop,
            # two trim/noop calls and one /pool. Include the snapshot itself.
            active = sum(6 + w["polls"] for w in waves)
            changes = [change(c, p) for c, p in zip(current, prior, strict=True)]
            require(changes[2][0] == active + outside + 1,
                    "probe total")
            delta = [tuple(v - old for v, old in zip(c, p, strict=True))
                     for c, p in zip(current, prior, strict=True)]
            steady = roles(*delta, active)
            cases.extend((u, g, i in steady) for i, (u, g) in enumerate(zip(*delta[:2], strict=True)))
            seen = {i for i, counts in enumerate(zip(*current, strict=True)) if any(counts)}
            first = {i for i in seen if not any(v[i] for v in prior)}
            upload = {i for i, value in enumerate(current[0]) if value}
            periods.append(dict(seen=len(seen), new=len(first), uploaded=len(upload),
                                first_upload=sum(not prior[0][i] for i in upload),
                                probe_only=sum(not current[0][i] and not current[1][i] for i in seen),
                                before=sample["before_settle_kib"], quiet=sample["quiet_kib"],
                                queued_ms=sample["queued_ns"] / 1e6))
            prior = current
        results[label, start]["periods"] = periods
    require(next(data, None) is None, "extra snapshot")
    verify_roles(cases)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--sha256", default=(HERE / "sha256").read_text().strip())
    args = parser.parse_args()
    print("size start policy misses | cumulative workers, upload workers, probe only, quiet KiB")
    for (label, start), result in replay(args.folder, args.sha256).items():
        print(label, start, result["build"], result["misses"],
              *([p[k] for p in result["periods"]] for k in ("seen", "uploaded", "probe_only", "quiet")))
