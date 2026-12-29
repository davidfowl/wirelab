"""Check one candidate's timing gates. Ranking and the final poll need live tests."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import ROOT, probe

LIB = ROOT / "src/blood"
MS = 1_000_000


def samples():
    yield 0, 0, 0
    since = 5000 * MS
    yield since, since + 10 * MS, 0  # The early-retirement control, independent of scheduling.
    for age in (100, 600, 1000):
        for delta in (-1, 0, 1):
            now = since + age * MS + delta
            expiry = now - 100 * MS
            for moved in (0, since - 1, since, since + 1, expiry - 1, expiry, expiry + 1, now, now + 1):
                yield since, now, moved


def function(source, name):
    start = source.index(f"priv fn {name}(")
    return source[start:source.index("\n}", start) + 2]


def fixture(rows, mutate, early=False):
    idle = (LIB / "idle.blood").read_text()
    if early:
        idle = probe.change(idle, "CROWD_INTERVAL_NS: u64 = 100000000", "CROWD_INTERVAL_NS: u64 = 10000000")
    room = (LIB / "room.blood").read_text()
    constants = [line for line in idle.splitlines() if line.startswith("priv const ")]
    code = ["namespace wire", *constants, function(idle, "patience")]
    # Isolate the ordinary time comparison from the table traversal.
    [line] = [line for line in function(room, "eligible_idle").splitlines() if "now >=" in line]
    gate = line.split(" && ")[-1].removesuffix(" {").replace("guest.since", "since")
    for name in ("bounded", "long"):
        extra = function(room, "protected_wait")
        if name == "long":
            extra = probe.change(extra, "since < RETURN_WINDOW_NS", "since < QUIET_NS")
        if mutate and name == "bounded":
            extra = probe.change(extra, "since < RETURN_WINDOW_NS", "since <= RETURN_WINDOW_NS")
        code.append(probe.change(extra, "protected_wait", f"protected_{name}"))
    code.append(f"""
priv fn check(since: u64, now: u64, moved: u64, expected: u64, current: bool, bounded: bool, extended: bool) {{
    let quiet = patience(moved, now)
    assert quiet == expected
    let allowed = {gate}
    assert allowed == current
    assert (allowed && !protected_bounded(since, moved, now)) == bounded
    assert (allowed && !protected_long(since, moved, now)) == extended
}}

test "watch eligibility agrees with Lean" {{""")
    for stamps, result in zip(rows, thresholds(rows), strict=True):
        args = [*map(str, stamps), *result.split()]
        code.append(f"    check({', '.join(args)})")
    return "\n".join([*code, "}", ""])


def thresholds(rows):
    args = [str(n) for row in rows for n in row]
    command = ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("Wait.lean")]
    return subprocess.check_output([*command, *args], text=True).splitlines()


def compare(mutate, early=False):
    rows = list(dict.fromkeys(samples()))
    source = fixture(rows, mutate, early)
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / "package.blood").write_bytes((LIB / "package.blood").read_bytes())
        (folder / "check.blood").write_text(source)
        print(f"{len(rows)} triples, {4 * len(rows)} assertions", flush=True)
        return subprocess.run(["blood", "test", "--engine", "native", "--release"],
                              cwd=folder, timeout=180).returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--mutate", action="store_true", help="make equality wait one tick too long")
    control.add_argument("--early", action="store_true", help="shorten the ordinary idle interval to 10 ms")
    args = parser.parse_args()
    raise SystemExit(compare(args.mutate, args.early))
