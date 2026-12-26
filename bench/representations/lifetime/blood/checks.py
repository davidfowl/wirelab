"""Replay the public split-head test with one connection scratch across both reads."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import HERE, prepare


def source(trial):
    original = (HERE.parents[1] / "borrowing/checks.blood").read_text()
    layer, name, test = original.partition('test "borrowed fields ')
    assert name and test.count("read_fields(") == 2
    if trial == "after":
        test = test.replace("let policy =", "let scratch = std.bytes.Bytes.new()\n                let policy =")
        for msg, limit, cap in [("first", "deadline(5000)", "FIRST_CAP"), ("second", "0", "64")]:
            call = f"mut {msg}, false, {limit}, .None) ?? 500) == 0"
            assert test.count(call) == 1
            test = test.replace(call, f"mut {msg}, {limit}, .None, mut scratch) ?? 500) == 0\n"
                                f"                assert scratch.len() == 0 && scratch.cap() == {cap}")
        test = test.replace("read_fields(", "initial_fields(")
    for width, retained in [(16, 64), (4096, 0)]:
        layer += f'\ntest "{width} byte padding, ' + (test.replace("0..4096", f"0..{width}")
                                                     .replace("+ 2048", f"+ {width // 2}")
                                                     .replace("FIRST_CAP", str(retained)))
    return layer


def check(trial):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        prepare(work, trial)
        package = work / "src/blood"
        (package / "checks.blood").write_text(source(trial))
        print(trial, flush=True)
        for args, n in [(["checks.blood"], 2), (["-k", "message "], 11)]:
            run = subprocess.run(["blood", "test", "--release", "--engine", "native", *args],
                                 cwd=package, check=True, stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, "BLOOD_NO_VERDICT_CACHE": "1"})
            print(run.stdout, end="", flush=True)
            if not {f"executed={n}", f"passed={n}"}.issubset(run.stdout.split()):
                raise RuntimeError(f"{trial} expected {n} native checks")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable Python assertions")
    for trial in ("before", "after"):
        check(trial)
