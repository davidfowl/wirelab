"""Check native return counters alongside unchanged cold limits."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.soak import run
from ..parked_collect.check import grants
from ..process_pages import quiet
from ..report import require
from ..shared_idle import replay as cold
from . import guard
from .capture import MODES, WIDTH

HERE = Path(__file__).parent
DIAGNOSTIC = "0837cce3a539c74ef059ed51a073811e2fd70d3243cd43e43b53c77cc3bbb2cf"


def counters(row, previous, mode):
    require(len(row) == WIDTH and all(type(v) is int and old <= v < 2**64
                                     for v, old in zip(row, previous, strict=True)), "counter regression")
    g, a, r, s, b, d, t = row
    require(r <= a and a + s <= g and d <= b and b + t <= r, "claim without allowance")
    require(mode == "two" or b == d == t == 0, "unexpected second pass")


def visitors(previous, current):
    deltas = [[v - old for old, v in zip(before, row, strict=True)]
              for before, row in zip(previous, current, strict=True)]
    active = [row for row in deltas if row[0]]
    return len(active), sum(row[2] > 0 for row in active), sum(row[5] > 0 for row in active)


def snapshots(records, cuts, mode):
    relevant = [cut for cut in cuts if cut["build"] == mode]
    for row, cut in zip(records, relevant, strict=True):
        require(all(row[k] == cut[k] for k in ("work", "period", "build")), "wrong counters")
        if not cut["period"]:
            old = [[0] * WIDTH] * run.WORKERS
        for point, before in zip(row["workers"], old, strict=True):
            counters(point, before, mode)
        guests, _, returned, _, _, follow, _ = (
            sum(point[i] - prev[i] for point, prev in zip(row["workers"], old, strict=True))
            for i in range(WIDTH))
        # Each steady client has a fresh connection. Fixed-count work
        # also has separate grants, refusals and an active probe. Add
        # settlement, at least one quiet poll and initial readiness.
        minimum = run.STEADY + 2 + int(cut["period"] == 0)
        if cut["work"] != "mixed":
            minimum += 2 * quiet.SLOTS + 1
        require(guests >= minimum, "fewer visits than connections")
        require(returned > 0, "no first return")
        if mode == "two":
            require(follow > 0, "no completed follow-up")
        yield dict(row, progress=visitors(old, row["workers"]))
        old = row["workers"]


def prove(records):
    data = [point for row in records for point in row["workers"]]
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Pass.lean",
         *(",".join(map(str, row)) for row in data)], text=True, timeout=90)
    require([tuple(map(int, line.split())) for line in output.splitlines()] ==
            [(r+d, 2*g, max(0, r+d-g)) for g, _, r, _, _, d, _ in data], "Lean pass bounds")
    for mode in MODES:
        part = [row for row in records if row["build"] == mode]
        progress = list(map(sum, zip(*(row["progress"] for row in part), strict=True)))
        ends = [row for i, row in enumerate(part) if i+1 == len(part) or part[i+1]["period"] == 0]
        totals = list(map(sum, zip(*(pt for row in ends for pt in row["workers"]), strict=True)))
        print(mode, "cumulative", totals, "active, first, second in same interval", progress)
    print(len(data), "worker rows,", sum(r+d > g for g, _, r, _, _, d, _ in data),
          "above one return per guest")


def wire(orders):
    # The diagnostic replaces the settlement URI. Keep the data and
    # inferred reads unchanged, adjust only the expected request width.
    points = quiet.points

    def expected(cuts):
        fixed = [cut for cut in cuts if cut["work"] != "mixed"]
        for cut, (received, planned, width) in zip(fixed, points(cuts), strict=True):
            extra = 0 if cut["build"] == "ordinary" else len(b"?returns")
            yield received, planned + extra, width

    with patch.object(quiet, "points", expected):
        quiet.prove(orders)


REJECTED = {
    "review": "a4caa727032c18cb1723b9e66da47a0523afdc6ac62de2c5ea62037c7ef7bd26",
    "repeat": "88ab84ce28669e908ff53a2a9119b3e9993852d91f26f03022900e4907827790",
}


def failed_block(order):
    # Preserve both complete blocks, including the failed ordinary samples.
    root = HERE / order
    paths = ("one.jsonl", "one/quiet.jsonl", "one/work/attempts.csv", "one/work/samples.csv", "failed.txt")
    hashes = [sha256((root / p).read_bytes()).digest() for p in paths]
    require(sha256(b"".join(hashes)).hexdigest() == REJECTED[order], "changed failed block")
    pins = {"ordinary": cold.PINS["ordinary"], "one": DIAGNOSTIC}
    block = cold.load(root / "one")
    with patch.object(cold, "ARMS", tuple(pins)):
        try:
            cold.trials(*block, pins, True)
        except ValueError as error:
            if str(error) != "progress or errors":
                raise
            print("FAIL", order, "one", (root / "failed.txt").read_text().strip())
        else:
            raise ValueError("lost response failure")
    return block


def replay(folder):
    orders, rows, results = [], [], []
    attempts = cold.load(folder / "first" / "one")[0]
    identities = {row["build"]: row["sha256"] for row in attempts}
    ordinary, diagnostic = identities["ordinary"], identities["one"]
    archive = folder.resolve() == HERE.resolve()
    if archive:
        for name in REJECTED:
            block = failed_block(name)
            # Check their counter rows and arithmetic too. Neither rejected
            # block can enter the set of complete pairs below.
            orders.append(block)
            rows.extend(snapshots(cold.records(folder / name / "one.jsonl"), block[2], "one"))
        require((ordinary, diagnostic) == (cold.PINS["ordinary"], DIAGNOSTIC), "archive digests")
    for reverse, series in enumerate(("first", "review")):
        for mode in MODES[::-1] if reverse else MODES:
            if archive and reverse and mode == "one":
                continue
            root = folder / series
            block = cold.load(root / mode)
            orders.append(block)
            pins = {"ordinary": ordinary, mode: diagnostic}
            with patch.object(cold, "ARMS", tuple(pins)):
                tested = cold.trials(*block, pins, reverse)
            results.extend((series, mode, row) for row in tested)
            rows.extend(snapshots(cold.records(root / f"{mode}.jsonl"), block[2], mode))

    for row, (mode, n) in zip(cold.records(folder / "guard.jsonl"), guard.CASES, strict=True):
        require((row["mode"], row["sha256"]) == (mode, diagnostic), "wrong guard control")
        guard.check(row["workers"], mode, n)
        print("guard", mode, n, "original two-visit prediction", guard.original(row["workers"], mode, n))
    grants(folder, dict.fromkeys(MODES, diagnostic))
    cold.prove(orders)
    wire(orders)
    prove(rows)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    root = parser.parse_args().folder
    results = replay(root)
    for series, mode, row in results:
        print(series, mode, row["build"], row["work"], "peak", row["high"],
              "gap", row["needed"], "driver misses", row["misses"], "over", row["over"])
    failures = sum(bool(r["misses"] or r["over"]) for _, _, r in results)
    rejected = len(REJECTED) if root.resolve() == HERE.resolve() else 0
    print("Replay complete.", failures, "of", len(results), "starts missed,", rejected, "additional rejected blocks")
    raise SystemExit(int(failures > 0 or rejected))
