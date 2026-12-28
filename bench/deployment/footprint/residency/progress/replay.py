"""Ask Vigil about the earliest and latest possible last application entry."""
from pathlib import Path
import subprocess
import tempfile

from .report import HERE, N, decisions, paced, read, require

MODEL = Path("spec/vigil/wave_progress.vigil")
TRACE = Path("spec/vigil/traces/wave_progress.trace")
# Zero-based wave index. Use both extremes of the launch's clock interval.
EXAMPLES = {(1, "stock", 0), (1, "stock", 1), (1, "stock", 55), (5, "limit", 14)}


def render(rows, examples=False):
    text = ["-- Native AOT. Nanoseconds from due. The entry bounds describe one wave twice."]
    for row in rows:
        for i, (case, timing, record) in enumerate(zip(decisions(row), paced.timeline(row),
                                                       row["progress"], strict=True)):
            key = row["batch"], row["arm"], i
            if examples and key not in EXAMPLES:
                continue
            (lo, hi, end, start, entry, finish), _, _ = case
            (due, _, release, _, period), _ = timing
            require(end == due + period == due + 50_000_000, "review Vigil period")
            for label, offset, count in (("earliest", hi, record[8]), ("latest", lo, record[7])):
                misses = [name for name, n in (("dispatch", record[5]), ("entry", count),
                                               ("complete", record[9])) if n < N]
                expected = "violates " + ", ".join(misses) if misses else "holds"
                # These are maxima over the same requests, not one exchange.
                marks = [due, release, start, entry - offset, finish]
                require(marks == sorted(marks), "wave order")
                text.extend(["", f'trace "{key[0]} {key[1]} wave {i} {label} entry"',
                             "  from scenario 1 seed 0", f"  expect {expected}"])
                for name, stamp in zip(("due", "release", "dispatched", "entered", "checked"), marks):
                    text.append(f"  {name}(1) {stamp - due}")
    return "\n".join(text) + "\n"


def check(rows):
    require(TRACE.read_text() == render(rows, True), "changed trace examples")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "bounds.trace"
        path.write_text(render(rows))
        result = subprocess.check_output(["vigil/bin/vigil", "judge", MODEL, path, "--unit", "ns"],
                                         text=True, timeout=90)
    n = sum(line.startswith("ok   ") for line in result.splitlines())
    require(n == 2 * sum(len(row["progress"]) for row in rows)
            and "not judged" not in result, "missing Vigil checks")
    print(n, "Vigil endpoint judgments matched the deadline counts")


if __name__ == "__main__":
    check(read(HERE / "trials.jsonl"))
