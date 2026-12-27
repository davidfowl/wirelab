"""Validate each portable outcome before comparing endpoint placement."""
import argparse
from itertools import combinations
from pathlib import Path
import subprocess

from .capture import schedule
from ..runtime_async.report import replay as report
from ..replay import require

HERE = Path(__file__).parent


def brackets(row):
    """Every pair of delivered writer reports in actual FIFO order."""
    reports = row["lines"][1:4]
    require(sorted(line[-1] for line, _ in reports) == list("123"), "writer identity")
    ordered = []
    for line, seen in reports:
        writer = row["writers"][int(line[-1]) - 1]
        expected = "written" if writer["written"] else "interrupted"
        require(line == f"{expected} {line[-1]}" and writer["printing"] <= seen, "report mismatch")
        ordered.append((writer["printing"], writer["printed"]))
    for first, second in combinations(ordered, 2):
        a, b = first
        c, d = second
        require(0 < a <= b and 0 < c <= d and a <= d, "impossible FIFO order")
        yield f"{a},{b},{c},{d}", "forced" if b < c else "ambiguous"


def verify_order(rows):
    samples = [pair for row in rows if row["traced"] for pair in brackets(row)]
    args, answers = zip(*samples)
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "First.lean", *args],
                                     text=True, stderr=subprocess.STDOUT, timeout=60)
    require(result.splitlines() == list(answers), "Lean publication order")
    return len(samples), answers.count("ambiguous")


def series(rows, reverse):
    require(rows[-1]["reverse"] is reverse, "changed direction")
    return report.episode(rows, plan=schedule(reverse))


def compare(folder):
    all_rows, failures = [], []
    pins = None
    for reverse, name, controls in ((False, "one", "controls"), (True, "two", "reverse")):
        data = report.records(folder / f"{name}.jsonl")
        if pins is None:
            pins = data[-1]["hosts"]
        require(data[-1]["hosts"] == pins, "adapter changed between runs")
        failures.extend((name, *miss) for miss in series(data, reverse))
        forced = report.records(folder / f"{controls}.jsonl")
        report.separate(forced, pins, modes=report.MODES[::-1] if reverse else report.MODES)
        all_rows.extend(data[:-2] + forced)
        for index, row in enumerate(data[:-2], 1):
            if row["phase"] != "during":
                continue
            reader = row["client"]["2"]
            origin = round(row["portable"]["2"]["origin"] * report.SECOND)
            decision = row.get("decision", {}).get("checked")
            print(name, index, "client/server", *[row["masks"][k][0] for k in ("client", "server")],
                  "read2 cpu/wait ms", *(round((reader[1][j] - reader[0][j]) / 1e6, 3) for j in (1, 2)),
                  "final check ms", round((decision - origin) / 1e6, 3) if decision else None,
                  "stop ms", row["verdict"].get("stop_ms"))
    print("Lean occupancy samples", report.check_lean(all_rows))
    print("Lean report pairs and ambiguous brackets", *verify_order(all_rows))
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    misses = compare(parser.parse_args().folder)
    print("misses", misses)
    raise SystemExit(int(bool(misses)))
