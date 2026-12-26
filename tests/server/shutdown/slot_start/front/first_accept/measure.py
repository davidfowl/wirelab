"""Compare the first accept on the launcher with the same two shipping baselines."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import subprocess

from ..placement import REPEAT, capture, compare
from ..registration import process_totals, samples, table

ORDER = [("first" if arm == "stock" else arm, reader) for arm, reader in REPEAT]


def verify_decisions(groups, totals):
    # Independently evaluate each block, then compare to the aggregate
    # classification used in the original benchmark.
    points = []
    keys = []
    for queued in (1, 128):
        for reader in ("overlap", "separate"):
            subset = [(r["arm"], times) for r, times in groups
                      if (r["queued"], r["reader"]) == (queued, reader)]
            for i in range(0, len(subset), 3):
                block = subset[i:i + 3]
                for metric in ("attempt", "accepted", "front", "reply", "last"):
                    ordered = sorted(block, key=lambda pair: pair[0] != "first")
                    values = [median(t[metric] for t in times) for _, times in ordered]
                    points.append(",".join(map(str, values)))
                    keys.append((queued, metric))
    model = Path(__file__).with_name("Compare.lean")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", model, *points], text=True)
    answers = [line for line in output.splitlines() if line in ("lower", "higher", "unclear")]
    checked = {}
    for key, answer in zip(keys, answers, strict=True):
        label = {"lower": "later", "higher": "earlier", "unclear": "unclear"}[answer]
        checked.setdefault(key, Counter())[label] += 1
    if not checked or any(totals[k] != counts for k, counts in checked.items()):
        raise ValueError("Lean comparison disagrees")


def report(path):
    groups = list(samples(map(json.loads, path.read_text().splitlines()), ORDER))
    table(groups, "first")
    print("queue event | candidate lower, higher, unclear")
    totals = {}
    for queued, _, key, counts in (*compare(groups), *process_totals(groups, "first")):
        totals.setdefault((queued, key), Counter()).update(counts)
    verify_decisions(groups, totals)
    for (queued, key), counts in totals.items():
        if sum(counts.values()) != 12:
            raise ValueError("missing comparison")
        # "later" in placement.direction means both baselines were later.
        print(queued, key, counts["later"], counts["earlier"], counts["unclear"])
    # Publish and Published bracket both SetResult calls. The second
    # timestamp cannot identify which thread made the accept attempt.
    for queued in (1, 128):
        for arm in ("async", "first"):
            cycles = [t for r, times in groups if (r["queued"], r["arm"]) == (queued, arm)
                      for t in times]
            print(queued, arm, "attempt before publication returned",
                  sum(t["attempt"] < t["published"] for t in cycles), "of", len(cycles))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        report(args.replay)
    else:
        capture(ORDER, True, registration=True)
