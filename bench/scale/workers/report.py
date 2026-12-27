"""Replay the complete five-round comparison, including failed launches."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from bench.scale.active import report as active
from bench.scale.idle import report as idle
from .capture import BUSY, ENGINES, QUIET, ROUNDS

HERE = Path(__file__).resolve().parent


def read(folder):
    ids = json.loads((folder / "artifacts.json").read_text())
    if set(ids) != {"blood", "nginx", "go-origin", "active"} or not all(
            re.fullmatch("[0-9a-f]{64}", value) for value in ids.values()):
        raise ValueError("missing executable fingerprint")
    with (folder / "active.jsonl").open() as stream:
        busy = active.read(stream, ROUNDS, ENGINES, BUSY)
    with (folder / "quiet.jsonl").open() as stream:
        quiet = idle.read(stream, ROUNDS, QUIET, ENGINES)
    for table in (busy, quiet):
        if any("pool" not in row for row in table.values() if row["server"] == "Blood"):
            raise ValueError("expected a live Blood attempt in every round")
    return busy, quiet


def paired(rows, size, metrics, columns):
    """Compare the same shuffled round, keeping both nginx runs distinct."""
    for reference in ENGINES[1:]:
        for column, label in columns:
            ratios = []
            for number in range(1, ROUNDS + 1):
                site = rows[number, size, "Blood"]
                other = rows[number, size, reference]
                if site["status"] == other["status"] == "ok":
                    ratios.append(metrics(site)[column] / metrics(other)[column])
            if len(ratios) == ROUNDS:
                print(size, label, "Blood /", reference, round(median(ratios), 3),
                      "lower in", sum(r < 1 for r in ratios), "of", ROUNDS)


def report(folder):
    busy, quiet = read(folder)
    failed = active.report(busy, ROUNDS, ENGINES, BUSY)
    failed |= idle.report(quiet, ROUNDS, QUIET, ENGINES)
    for label, table in (("active", busy), ("quiet", quiet)):
        complete = [row for row in table.values() if row["status"] == "ok"]
        print(label, len(complete), "of", len(table), "trials completed,",
              sum(row.get("burst", row)["checked"] for row in complete), "checked GETs")
    paired(busy, 1000, active.metrics, [(0, "GET/s"), (1, "CPU"), (3, "p99")])
    for size in QUIET:
        paired(quiet, size, idle.metrics, [(3, "first-p99"), (9, "paused-PSS")])
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    raise SystemExit(report(parser.parse_args().folder))
