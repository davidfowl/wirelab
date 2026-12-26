"""Replay each observed idle decision with both thresholds on the same clocks."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.library.idle_slots import SLOTS
from ...clock.replay import require

HERE = Path(__file__).resolve().parent


def decisions(samples, *, program=HERE / "Decision.lean"):
    if not samples:
        return []
    answers = []
    with TemporaryDirectory() as tmp:
        # Import Window's declarations, excluding its standalone CLI.
        source = (HERE.parent / "Window.lean").read_text()
        require(source.count("\ndef main ") == 1, "missing Window entry point")
        module = Path(tmp) / "Window.lean"
        module.write_text(source.split("\ndef main ")[0] + "\n")
        lean = ["lean", "-DwarningAsError=true"]
        subprocess.run([*lean, f"--root={tmp}", "-o", module.with_suffix(".olean"), module],
                       check=True, timeout=60)
        for offset in range(0, len(samples), 4096):
            batch = samples[offset:offset + 4096]
            args = [str(n) for event in batch for n in event[1:4]]
            result = subprocess.run([*lean, "--run", program, *args],
                                    env=dict(os.environ, LEAN_PATH=tmp), text=True,
                                    capture_output=True, timeout=60)
            require(result.returncode == 0, "invalid decision: " + result.stderr[:200])
            lines = result.stdout.splitlines()
            require(len(lines) == len(batch), "missing decision")
            answers.extend(tuple(map(int, line.split())) for line in lines)
    return answers


def validate_stages(rows):
    samples, results = [], []
    for row in rows:
        require(row.get("policy") in ("current", "gap", "window") and isinstance(row.get("events"), list),
                "missing policy or events")
        previous = {}
        counts = dict(samples=len(row["events"]), changed_limit=0, changed_gate=0, first=0,
                      rescued=0, retired=0)
        for event in row["events"]:
            require(isinstance(event, (list, tuple)) and len(event) == 7 and
                    all(type(n) is int and 0 <= n < 2**64 for n in event), "invalid idle sample")
            index, mine, now, _, limit, early, stage = event
            require(index < SLOTS["blood"] and stage <= 3, "invalid worker or stage")
            require(early == int(now - mine < limit) and not (early and stage), "wrong timing gate")
            old, last, prior = previous.get(index, (0, 0, 0))
            require(now >= last and (mine == old or mine >= last), "invalid idle order")
            require(prior < 2 or old != mine, "continuing after a final read")
            # A stage 1 can end without a logged second choice, e.g. on
            # arrival of a request before the next time check.
            if stage >= 2:
                require(old == mine and prior == 1, "final read without a matching first choice")
            previous[index] = mine, now, stage
            if stage:
                counts[("first", "rescued", "retired")[stage - 1]] += 1
            samples.append(event)
        results.append(counts)

    return samples, results


def check(rows):
    require(all(row.get("policy") in ("current", "window") for row in rows), "invalid policy")
    samples, results = validate_stages(rows)
    answers = iter(decisions(samples))
    for row, counts in zip(rows, results, strict=True):
        for event in row["events"]:
            current, window, differs = next(answers)
            require(event[4] == (current if row["policy"] == "current" else window), "wrong threshold")
            counts["changed_limit"] += current != window
            counts["changed_gate"] += differs
    return results
