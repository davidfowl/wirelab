"""Compare native Blood's waiting predicate with Lean at clock boundaries."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..clock.probe import prepare
from ..clock.replay import require
from .decision import thresholds

MS = 1_000_000


def samples():
    mine = 5000 * MS
    for limit in (100, 700, 1000):
        for delta in (-1, 0, 1):
            now = mine + limit * MS + delta
            expiry = now - 100 * MS
            for moved in (0, mine - 1, mine, expiry - 1, expiry, expiry + 1, now, now + 1):
                yield mine, now, moved


def expression(source):
    begin = source.index("    let threshold = ")
    end = source.index(" || !is_full(listener)", begin)
    return source[begin:end].replace("\n    if now - mine ", "\n    now - mine ")


def test_source(work, mutate):
    plain, traced = [(work / "window" / kind / "src/blood/idle.blood").read_text()
                     for kind in ("plain", "probe")]
    body = expression(plain)
    require(body == expression(traced), "probe changed the predicate")
    if mutate:
        require("< threshold" in body, "missing threshold comparison")
        body = body.replace("< threshold", "<= threshold")
    triples = list(samples())
    limits = thresholds("window", triples)
    checks = [f"    assert wait_at({mine}, {now}, {moved}) == {str(now - mine < limit).lower()}"
              for (mine, now, moved), limit in zip(triples, limits, strict=True)]
    return f"""
priv fn wait_at(mine: u64, now: u64, moved: u64) -> bool {{
{body}
}}

test "idle window agrees with Lean" {{
""" + "\n".join(checks) + "\n}\n"


def compare(work, mutate=False):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        prepare(folder, work / "window/plain")
        lib = folder / "src/blood"
        with (lib / "idle_tests.blood").open("a") as tests:
            tests.write(test_source(work, mutate))
        return subprocess.run(["blood", "test", "--engine", "native", "--release",
                               "-k", "idle window agrees with Lean"], cwd=lib, timeout=300).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--mutate", action="store_true")
    args = parser.parse_args()
    raise SystemExit(compare(args.work, args.mutate))
