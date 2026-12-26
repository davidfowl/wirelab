"""Compare the first accept on the launcher with the same two shipping baselines."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import subprocess

from ..placement import REPEAT, capture, compare, direction
from ..registration import process_totals, samples, table

ORDER = [("first" if arm == "stock" else arm, reader) for arm, reader in REPEAT]


def verify_decisions(groups, totals):
    # Independently evaluate each block, then compare to the aggregate
    # classification used in the original benchmark.
    points = []
    decisions = []
    for queued in (1, 128):
        for reader in ("overlap", "separate"):
            subset = [(r["arm"], times) for r, times in groups
                      if (r["queued"], r["reader"]) == (queued, reader)]
            for i in range(0, len(subset), 3):
                block = subset[i:i + 3]
                ordered = sorted(block, key=lambda pair: pair[0] != "first")
                for metric in ("attempt", "accepted", "to_session", "front", "reply", "last"):
                    values = [median(t[metric] for t in times) for _, times in ordered]
                    points.append(",".join(map(str, values)))
                    decisions.append((queued, reader, i // 3, metric, direction(*values)))
    model = Path(__file__).with_name("Compare.lean")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", model, *points], text=True)
    answers = [line for line in output.splitlines() if line in ("lower", "higher", "unclear")]
    checked = {}
    for (queued, reader, block, metric, expected), answer in zip(decisions, answers, strict=True):
        label = {"lower": "later", "higher": "earlier", "unclear": "unclear"}[answer]
        if label != expected:
            raise ValueError(f"Lean disagreement at {queued} {reader} block {block} {metric}")
        checked.setdefault((queued, metric), Counter())[label] += 1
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
    print("reader entered after launch, after write start, reply before write resumption")
    print(sum(t["receive"] > 0 for _, times in groups for t in times),
          sum(t["receive"] > t["write"] for _, times in groups for t in times),
          sum(t["reply"] < t["written"] for _, times in groups for t in times))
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
