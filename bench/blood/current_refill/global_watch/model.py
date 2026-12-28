"""Check admission choices against the native scan and the recorded control."""
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copy
import subprocess
from tempfile import TemporaryDirectory

from .. import queue_full
from ...return_seat.model import PIN
from ..gates import require

HERE = Path(__file__).resolve().parent
NEVER = 2**64 - 1
NOW, QUIET = 1_000_000_000, 100_000_000


def check(mode, *terms, module="Election"):
    jar = Path(os.environ.get("TLC_JAR", "../scratch/tla2tools.jar")).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "wrong TLC")
    with TemporaryDirectory() as tmp:
        copy(HERE / f"{module}.tla", tmp)
        Path(tmp, f"{module}.cfg").write_text(
            f'INIT Init\nNEXT Next\nCONSTANT Mode = "{mode}"\nINVARIANT Goal\n')
        r = subprocess.run(["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                            f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                            "-fp", "0", "-seed", "1", module], cwd=tmp, capture_output=True,
                           text=True, timeout=60)
    if terms:
        final = r.stdout.rsplit("State ", 1)[-1]
        require(r.returncode != 0 and "Invariant Goal is violated" in r.stdout
                and all(term in final for term in terms), r.stdout[-800:])
    else:
        require(r.returncode == 0 and "No error has been found" in r.stdout, r.stdout[-800:])
    print(mode, next(line for line in r.stdout.splitlines() if "distinct states found" in line))


def lean(rows):
    args = [",".join(map(str, row)) for row in rows]
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Election.lean",
                                   *args], text=True).splitlines()
    require(len(out) == len(args), "missing result")
    return out


def cases():
    limit = NOW - QUIET
    return [(x, NEVER, NEVER, NEVER) for x in (0, 1, limit-1, limit, limit+1, NOW, NOW+1, NEVER)] + [
        (3, 2, 1, 4), (1, 1, 1, 1), (NEVER, 3, 3, NEVER), (NEVER, NEVER, 3, 1),
        (2, 0, 1, 3), (2, NEVER, 1, 0), (NEVER, 2, NEVER, 1)]


def native(*, break_tie=False):
    source = (HERE / "directory.blood.in").read_text()
    start = source.index("priv struct Choice {")
    rule = source[start:source.index("\n}", source.index("priv fn consider(", start)) + 2]
    if break_tie:
        require(rule.count("stamp < pick.oldest") == 1, "different comparator")
        rule = rule.replace("stamp < pick.oldest", "stamp <= pick.oldest")
    lines = [f"priv const NEVER: u64 = {NEVER}", rule]
    answers = lean([(1, NOW, QUIET, *xs) for xs in cases()])
    for i, (xs, answer) in enumerate(zip(cases(), answers, strict=True)):
        lines += [f'test "election {i}" {{', "    let result = Choice {}"]
        for j in (0, 2):
            lines += [f"    let part{j}: Vec<u64> = [{xs[j]}, {xs[j+1]}]",
                      f"    consider(mut result, part{j}, {j}, {NOW}, {QUIET})"]
        if answer == "vacant":
            lines.append("    assert !result.full")
        else:
            stamp, place, count = map(int, answer.split())
            lines += ["    assert result.full", f"    assert result.oldest == {stamp}",
                      f"    assert result.slot == {place}", f"    assert result.eligible == {count}"]
        lines.append("}")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        copy(HERE.parents[3] / "src/blood/package.blood", root)
        (root / "check.blood").write_text("\n".join(lines) + "\n")
        result = subprocess.run(["blood", "test", "--engine", "native", "--release"],
                                cwd=root, capture_output=True, text=True, timeout=90)
        return result


def ranks(rows):
    answers = lean([(0, row["waiting"], *row["closed"]) for row in rows])
    verdicts = []
    for row, answer in zip(rows, answers, strict=True):
        expected = row["closed"] == list(range(row["waiting"]))
        require(answer == str(expected).lower(), "closure ranks disagree")
        verdicts.append(expected)
    return verdicts


def historical():
    rows = list(map(json.loads, (HERE.parent / "queue-full.jsonl").read_text().splitlines()))
    for row, case in zip(rows, queue_full.plan(), strict=True):
        require(case == (row["waiting"], row["count"], row["name"])
                and row["sha256"] == queue_full.PINS[row["name"]], "wrong control")
    actual = ranks(rows)
    require(actual == [w == 0 or (k == 1 and arm == "bounded")
                       for w, k, arm in queue_full.plan()], "lost a counterexample")
    print("closure ranks", sum(actual), "met,", len(rows) - sum(actual), "missed")


if __name__ == "__main__":
    historical()
    result = native()
    output = result.stdout + result.stderr
    require(result.returncode == 0 and "executed=15 passed=15 failed=0" in output, output)
    print("native scan matched Lean on 15 inputs")
    test = native(break_tie=True)
    output = test.stdout + test.stderr
    require(test.returncode == 1 and "executed=15 passed=13 failed=2" in output
            and all(f"assert failed in wire:election {i}#" in output for i in (9, 10)), output)
    print("late tie rejected on both equal minima")
    check("locked")
    check("staleWaiter", "retired = 2", "used = 2", 'fault = "twice"')
    check("witness", "retired = 1", "used = 1")
    for mode, fault in (("local", "younger"), ("spare", "vacancy"),
                        ("inherited", "changed"), ("unlocked", "younger"),
                        ("unreserved", "twice")):
        check(mode, f'fault = "{fault}"')
    check("deferred", module="Publication")
    for mode in ("assumeIdle", "skipLater"):
        check(mode, "phase = 3", "mirror =", "seats =", module="Publication")
    check("visible", "phase = 3", "seats = <<3, 2>>", module="Publication")
