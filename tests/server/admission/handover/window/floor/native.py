"""Compare Blood's idle floor and selection boundary with Floor.lean."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ...clock.probe import change, prepare
from .replay import thresholds

MS = 1_000_000
NAME = "idle floor agrees with Lean"


def samples():
    # Zero is the no-move sentinel even in the first 100 ms of clock time.
    yield 1, 1, 0
    mine = 5000 * MS
    for delta in (-1, 0, 1):
        yield mine, mine + 100 * MS + delta, mine
        for age in (600 * MS, 1000 * MS):
            now = mine + age + delta
            expiry = now - 100 * MS
            # The move load follows the clock read and can see a newer stamp.
            for moved in (0, mine - 1, mine, expiry - 1, expiry, expiry + 1, now + 1):
                yield mine, now, moved


def test_source(source, mutate):
    # Keep the real patience function. Replace only the atomic load with
    # its sampled value in the comparison from should_give_up.
    [line] = [s.strip() for s in source.splitlines() if "if now - mine < patience(" in s]
    condition = line.removeprefix("if ").split(" || !is_full(listener)")[0]
    condition = change(condition, "listener.moved.load(.SeqCst)", "moved")
    if mutate:
        condition = change(condition, "< patience", "<= patience")
    triples = list(samples())
    checks = []
    for (mine, now, moved), (_, floor) in zip(triples, thresholds(triples), strict=True):
        checks.append(f"    assert patience({moved}, {now}) == {floor}")
        early = str(now - mine < floor).lower()
        checks.append(f"    assert floor_early({mine}, {now}, {moved}) == {early}")
    return f"""
priv fn floor_early(mine: u64, now: u64, moved: u64) -> bool {{
    {condition}
}}

test "{NAME}" {{
""" + "\n".join(checks) + "\n}\n"


def compare(work, mutate=False):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder, work / "floor/plain")
        lib = folder / "src/blood"
        with (lib / "idle_tests.blood").open("a") as tests:
            tests.write(test_source((lib / "idle.blood").read_text(), mutate))
        return subprocess.run(["blood", "test", "--engine", "native", "--release", "-k", NAME],
                              cwd=lib, timeout=300).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--mutate", action="store_true")
    args = parser.parse_args()
    raise SystemExit(compare(args.work, args.mutate))
