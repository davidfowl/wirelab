"""Separate the two matched 65-waiter comparisons from steady throughput."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess

from .burst import BALANCED, HERE, measure, require

REFILL = "ef013826931cf46df4fee5798d771a139c425b5f"
ORIGINAL = "6a9ecc3a5b4ef679fe8d82499c9ff647c7f3091bd129370ea3a7c04586d9b77d"
QUEUED = "b43615074d1f19f68d1496ec0bcb755fdaaffc12657a38d7ec26298fb72e9a91"


def describe(name, row, pin):
    require(row["sha256"] == pin and row["server_ns"] > 0, "wrong binary or CPU")
    spread, missed, worst = measure(row)
    sent = row["stamps"][-1][1]
    print(name, missed, *(round(v/1e6, 3) for v in (spread, sent, worst, row["server_ns"])),
          *row["pss_kib"])
    return missed


def replay(tree):
    print("arm late starts_span_ms last_sent_ms worst_elapsed_ms server_CPU_ms PSS_before_after_KiB")
    total = 0
    for suffix in ("", "-reverse"):
        lines = (HERE / ("balanced-full" + suffix + ".jsonl")).read_text().splitlines()
        row, = [r for r in map(json.loads, lines) if (r["count"], r["waiting"]) == (4, 65)]
        total += describe("Blood" + suffix, row, BALANCED)
    for file, pin in (("balance-burst", ORIGINAL), ("refill-burst", QUEUED),
                      ("refill-burst-repeat", QUEUED)):
        target = f"{REFILL}:bench/scale/rattle_watches/{file}.jsonl"
        row = json.loads(subprocess.check_output(["git", "-C", tree, "show", target]))
        require(row["arm"] == "four", "watch count")
        total += describe("Rattle-" + file, row, pin)
    return int(total != 0)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path)
    raise SystemExit(replay(parser.parse_args().tree))
