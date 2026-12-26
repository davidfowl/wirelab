"""Check the full callback schedule and replay every observed outcome in Lean."""
import argparse
import csv
from itertools import product
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
HEADER = "kind,error,completion,timer,offset,cancel,token,outcome".split(",")
OUTCOMES = {"ApplicationFailed", "ResponseTimeout", "HandoffTimeout", "Cancelled"}
BUDGET = 1_000_000  # 100 ms in TimeSpan ticks


def schedules():
    for key in product(("producer", "connect", "upgrade"), ("invalid", "io"),
                       ("sync", "async", "resume"), ("held", "fired"), ("-1", "0", "1"), ("0", "1")):
        if key[2] == "resume" and (key[3] != "held" or key[5] != "0"):
            continue
        if key[3:5] != ("fired", "-1"):
            yield key


def statements(rows):
    remaining = set(schedules())
    for i, row in enumerate(rows, 2):
        if len(row) != len(HEADER) or tuple(row[:6]) not in remaining:
            raise ValueError(f"Unknown or duplicate schedule at row {i}: {row}")
        remaining.remove(tuple(row[:6]))
        kind, _, _, timer, offset, cancel, token, outcome = row
        if token not in ("0", "1") or outcome not in OUTCOMES:
            raise ValueError(f"Unknown observation at row {i}: {row}")
        # The clock starts at zero before the head. Even when suspended,
        # the callback is the final operation advancing the clock.
        flags = " ".join(str(b).lower() for b in (timer == "fired", cancel == "1", token == "1"))
        yield (f"-- CSV row {i}: {','.join(row)}\n"
               f"example : Deadline.Observed .{kind} 0 {BUDGET} {BUDGET + int(offset)} "
               f"{flags} .{outcome} := by decide")
    if remaining:
        raise ValueError(f"Missing {len(remaining)} schedules, including {min(remaining)}")


def replay(path: Path):
    with path.open(newline="") as source:
        rows = csv.reader(source, strict=True)
        if next(rows, None) != HEADER:
            raise ValueError("Wrong CSV header")
        checks = list(statements(rows))
    proof = (HERE / "Deadline.lean").read_text() + "\n" + "\n".join(checks)
    result = subprocess.run(["lean", "--stdin"], input=proof, text=True, cwd=HERE,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if result.returncode or "sorryAx" in result.stdout:
        raise ValueError(result.stdout)
    print(result.stdout, end="")
    print(f"{len(checks)} callback observations checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    replay(parser.parse_args().path)
