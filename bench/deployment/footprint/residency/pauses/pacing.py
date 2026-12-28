"""Project the archived Go wave boundaries onto Vigil's two-wave clock."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory

from .report import HERE, paced, require

TRACE = Path("spec/vigil/traces/pacing.trace")
# Round, setting and zero-based second wave. CI keeps one ordinary
# pair, one fresh overrun and one inherited miss with a short span.
EXAMPLES = {(1, "stock", 2), (1, "stock", 46), (2, "limit", 81)}


def render(rows, examples):
    lines = ["-- Native AOT diagnostic workload. Nanoseconds since the previous target."]
    for row in rows:
        for i, ((due, previous, release, finish, period), (_, _, late)) in enumerate(paced.timeline(row)):
            key = row["batch"], row["arm"], i
            if i == 0 or (examples and key not in EXAMPLES):
                continue
            misses = []
            if previous > due:
                misses.append("previous_wave")
            if late:
                misses.append("scheduled")
            if finish - release > period:
                misses.append("after_release")
            expected = "violates " + ", ".join(misses) if misses else "holds"
            scenario = 2 if previous > due else 4 if finish - release > period else 1
            lines.extend(["", f'trace "{key[0]} {key[1]} waves {i-1} and {i}"',
                          f"  from scenario {scenario} seed 0", f"  expect {expected}"])
            marks = [(due - period, "origin"), (due, "target"), (previous, "previous"),
                     (release, "release"), (finish, "checked")]
            for t, name in sorted(marks):
                lines.append(f"  {name}(1) {t - due + period}")
    return "\n".join(lines) + "\n"


def check_grid(trace):
    # A Vigil deadline only bounds how late the target may be. Check
    # the emitted timestamps too, before trusting a standalone verdict.
    period = paced.clocks.INTERVAL_NS
    cases = trace.split('\ntrace "')[1:]
    require(bool(cases), "missing driver traces")
    for case in cases:
        stamps = [line.split() for line in case.splitlines()[1:]]
        for name, exact in (("origin(1)", 0), ("target(1)", period)):
            require([s[1:] for s in stamps if s and s[0] == name] == [[str(exact)]],
                    "changed driver grid")


def check(rows, write=False):
    examples = render(rows, True)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "all.trace"
        trace = render(rows, False)
        check_grid(trace)
        check_grid(examples)
        path.write_text(trace)
        output = subprocess.check_output(["vigil/bin/vigil", "judge", "spec/vigil/pacing.vigil",
                                          path, "--unit", "ns"], text=True)
        count = sum(line.startswith("ok   ") for line in output.splitlines())
        require(count == sum(len(row["wave_ns"]) - 1 for row in rows)
                and "not judged" not in output, "missing Vigil judgments")
        print(count, "adjacent pairs matched Vigil")
    if write:
        with TRACE.open("x") as target:
            target.write(examples)
    require(TRACE.read_text() == examples, "changed examples")


if __name__ == "__main__":
    with (HERE / "trials.jsonl").open() as archive:
        next(archive)
        check(list(map(json.loads, archive)), sys.argv[1:] == ["--write"])
