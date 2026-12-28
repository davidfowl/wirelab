"""Compile the two scheduling helpers, including observations on either side of both bounds."""
from itertools import product
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from .build import paired, checked, trial, change
from .replay import HERE, MS, require
from ...production import function


def check():
    source = paired(checked(trial.wakeup(trial.watcher(preimage.source(preimage.ROOM)))))
    idle = preimage.source(preimage.IDLE)
    constants = [line for line in idle.splitlines() if line.startswith(("priv const CROWD_INTERVAL_NS:",
                                                                        "priv const GRACE_NS:"))]
    require(len(constants) == 2, "unexpected clock constants")
    look, turn = (function(source, name) for name in ("following_scan", "confirm_after"))
    changed = change(turn, "confirm_after", "no_floor")
    changed = change(changed, "if due > floor { due } else { floor }", "due")
    n = 9*MS
    points = []
    for gap, offset in product((50*MS, 100*MS-1, 100*MS, 100*MS+1, 150*MS),
                               (0, 50*MS-1, 50*MS, 50*MS+1)):
        points.append((n, n+gap, n+gap+offset))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Pair.lean"],
                                     input="".join(f"{n} {f} {t}\n" for n, f, t in points), text=True)
    code = ["namespace wire", *constants, look, turn, changed, 'test "paired deadlines" {']
    detected = 0
    for (n, f, t), line in zip(points, result.splitlines(), strict=True):
        earliest, deadline = map(int, line.split())
        code.extend([f"    assert following_scan({n}, {f}) == {earliest}",
                     f"    assert confirm_after({t}, {f+100*MS}) == {deadline}",
                     f"    assert no_floor({t}, {f+100*MS}) == {t+50*MS}"])
        detected += deadline != t+50*MS
    require(detected == 10, "control coverage")
    with TemporaryDirectory() as work:
        root = Path(work)
        (root/"package.blood").write_bytes((trial.ROOT/"src/blood/package.blood").read_bytes())
        (root/"pair.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=root, check=True)
    print(len(points), "pairs, missing floor changed", detected)


if __name__ == "__main__":
    check()
