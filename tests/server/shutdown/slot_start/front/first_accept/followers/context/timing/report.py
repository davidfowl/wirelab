"""Pair the front reply and last handler within the same three-process block."""
from collections import Counter
import json
import lzma
import subprocess
from pathlib import Path
from statistics import median

from ...reader.wait import replay
from ...reader.replay import window, bounds
from .capture import wait
from .identity import verify

HERE = Path(__file__).parent
METRICS = ("accepted", "reply", "last", "reply95", "last95", "dispatch", "cpu", "allocated", "client")


def read(path):
    with lzma.open(path, "rt") as stream:
        return list(map(json.loads, stream))


def values(row, times):
    def tail(key):
        # Nearest-rank p95, the 24th of 25 launches.
        return sorted(t[key] for t in times)[23]

    points = {k: median(t[k] for t in times) for k in METRICS[:3]}
    return dict(**points, reply95=tail("reply"), last95=tail("last"),
                dispatch=median(t["front"] - t["accepted"] for t in times),
                cpu=row["processCpuMs"], allocated=row["processAllocatedBytes"], client=row["clientCpuNs"])


def comparison(block):
    candidate, = [p for arm, p in block if arm == "first"]
    a, b = [p for arm, p in block if arm == "async"]
    # The older harness describes the direction of the *controls*.
    labels = {"later": "lower", "earlier": "higher", "unclear": "unclear"}
    return {k: labels[wait.placement.direction(candidate[k], a[k], b[k])] for k in METRICS}


def blocks(groups):
    outcomes = []
    for offset in range(0, len(groups), 3):
        chunk = groups[offset:offset + 3]
        if len(chunk) != 3 or len({(r["queued"], r["reader"], r["mode"]) for r, _ in chunk}) != 1:
            raise ValueError("unmatched block")
        outcomes.append(comparison([(r["arm"], values(r, ts)) for r, ts in chunk]))
    return outcomes


def verify_extra(groups, trials):
    # Reuse the same proved strict spread predicate on the three new
    # time metrics. Each argument is an integer nanosecond triple.
    args, expected = [], []
    for i, trial in enumerate(trials):
        ordered = sorted(groups[3*i:3*i+3], key=lambda pair: pair[0]["arm"] != "first")
        points = [values(row, ts) for row, ts in ordered]
        for metric in ("dispatch", "reply95", "last95"):
            args.append(",".join(str(v[metric]) for v in points))
            expected.append(trial[metric])
    proof = HERE.parents[2] / "Compare.lean"
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", proof, *args],
                                     text=True, timeout=60)
    if [line for line in output.splitlines() if line in ("lower", "higher", "unclear")] != expected:
        raise ValueError("Lean spread disagreement")


def progress(groups):
    # Compute intervals before taking medians. Subtracting two separate
    # medians can compare different requests.
    measures = (lambda t: t["accepted"], lambda t: t["front"] - t["accepted"],
                lambda t: t["session"] - t["accepted"], lambda t: t["front"] - t["session"])
    return [round(median(median(f(t) for t in ts) for _, ts in groups) / 1000, 2) for f in measures]


def costs(groups):
    rows = []
    infeasible = [0, 0]
    waits = []
    for row, times in groups:
        v = values(row, times)
        rows.append([v["reply"]/1000, v["reply95"]/1000, v["last"]/1000, v["last95"]/1000,
                     v["cpu"]*1000/row["cycles"], v["allocated"]/row["cycles"],
                     v["client"]/1000/row["cycles"]])
        for t, pair in zip(times, row["readerClock"], strict=True):
            readings, _ = window(t, pair, 6)
            for i, args in enumerate(readings):
                infeasible[i] += bounds(*args) is None
            waits.append(readings[0][-1])
    return [round(median(c), 2) for c in zip(*rows)], round(median(waits)/1000, 2), infeasible


def analyze(data, labelled):
    for row in data:
        verify(row, labelled)
    for mode, rows in replay.split(data).items():
        # Keep the existing complete checks, including their Lean comparisons.
        replay.audit(mode, rows)
        samples = list(replay.followers.samples(rows, replay.ORDER))
        for q in (1, 128):
            full = [(r, t) for r, t in samples if r["queued"] == q]
            trials = blocks(full)
            if len(trials) != 12:
                raise ValueError("missing controls")
            verify_extra(full, trials)
            for key in METRICS:
                cells = Counter(d[key] for d in trials)
                print(mode, q, key, "lower higher unclear", *(cells[k] for k in ("lower", "higher", "unclear")))
            gains = [d for d in trials if d["accepted"] == "lower"]
            print(mode, q, "among earlier accepts", len(gains), "longer accept-to-handler",
                  sum(d["dispatch"] == "higher" for d in gains),
                  "earlier replies", sum(d["reply"] == "lower" for d in gains))
            for mask in ("overlap", "separate"):
                cases = blocks([(r, ts) for r, ts in full if r["reader"] == mask])
                print(mode, q, mask, "reply/last", dict(Counter((d["reply"], d["last"]) for d in cases)))
            for arm in ("async", "first"):
                group = [(r, ts) for r, ts in full if r["arm"] == arm]
                print(mode, q, arm, "costs", *costs(group))
                print(mode, q, arm, "accept, dispatch, to session, to handler (us)", progress(group))


if __name__ == "__main__":
    print("Median process values: reply p50/p95, last p50/p95 (us), server CPU us, allocated B, "
          "client CPU us per launch. Median runnable wait us. Infeasible schedstat/thread counts.")
    for name in ("labelled", "review"):
        print(name, flush=True)
        analyze(read(HERE / (name + ".jsonl.xz")), name == "labelled")
