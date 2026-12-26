"""Check the disposable Blood gap rule and its exact waiting boundary against Lean."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ...clock.probe import change, prepare
from .oracle import thresholds

MS = 1_000_000


def samples():
    mine = 5000 * MS
    # One nanosecond around the first eligible instant and the 300 ms cap transition.
    moves = [(0, 100 * MS), (mine - 1, 100 * MS), (mine, 400 * MS),
             (mine + 200 * MS, 600 * MS), (mine + 300 * MS - 1, 700 * MS - 1),
             (mine + 300 * MS, 700 * MS), (mine + 350 * MS, 700 * MS)]
    for moved, age in moves:
        for delta in (-1, 0, 1):
            yield mine, mine + age + delta, moved
            if moved >= mine:
                yield mine, moved + 100 * MS + delta, moved
    # Recent progress overrides the cap. The load can see a stamp newer than now.
    for delta in (-1, 0, 1):
        now = mine + 1000 * MS + delta
        for moved in (now - 100 * MS, now - 100 * MS + 1, now + 1):
            yield mine, now, moved


def test_source(source, mutate):
    # Extract the actual rejection condition, substituting the sampled clock
    # for the atomic load. Only the comparison changes in the negative control.
    [condition] = [line.strip().removeprefix("if ").split(" || !is_full(listener)")[0]
                   for line in source.splitlines() if "if now - mine < gap_threshold(" in line]
    condition = change(condition, "listener.moved.load(.SeqCst)", "moved")
    if mutate:
        condition = change(condition, "< gap_threshold", "<= gap_threshold")
    triples = list(samples())
    checks = []
    for triple, (_, gap, _) in zip(triples, thresholds(triples), strict=True):
        mine, now, moved = triple
        args = f"{mine}, {now}, {moved}"
        checks.append(f"    assert gap_threshold({args}) == {gap}")
        checks.append(f"    assert gap_early({args}) == {str(now - mine < gap).lower()}")
    return f"""
priv fn gap_early(mine: u64, now: u64, moved: u64) -> bool {{
    {condition}
}}

test "idle gap agrees with Lean" {{
""" + "\n".join(checks) + "\n}\n"


def compare(work, mutate=False):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder, work / "gap/plain")
        lib = folder / "src/blood"
        with (lib / "idle_tests.blood").open("a") as tests:
            tests.write(test_source((lib / "idle.blood").read_text(), mutate))
        return subprocess.run(["blood", "test", "--engine", "native", "--release",
                               "-k", "idle gap agrees with Lean"], cwd=lib, timeout=300).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--mutate", action="store_true")
    args = parser.parse_args()
    raise SystemExit(compare(args.work, args.mutate))
