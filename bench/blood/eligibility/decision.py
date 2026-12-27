"""Compare the generated native timer to Lean, including two deliberately wrong versions."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.boundary import function
from .build import PIN, ROOT, change, watcher
from .capture import MS, require

HERE = Path(__file__).parent
NEVER = (1 << 64) - 1


def prove(points):
    arguments = [",".join(map(str, p)) for p in points]
    text = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Eligible.lean",
                                    *arguments], text=True, timeout=120)
    return list(map(int, text.splitlines()))


def boundaries():
    n = 1000*MS
    yield n, NEVER, 0, 0
    for delta in (-1, 0, 1):
        for age in (0, 50, 100, 550, 600):
            since = n-age*MS+delta
            if since <= n:
                yield n, since, 0, 0
                yield n, since, since, 0
        for moved in (0, n-600*MS, n-400*MS, n-300*MS, n, n+10*MS):
            yield n, n-600*MS, moved+delta if moved else 0, 0
        for first in (n-100*MS, n-70*MS, n-50*MS, n-20*MS, n):
            if first+delta <= n:
                yield n, n-50*MS, 0, first+delta


def check():
    def source(file):
        return subprocess.check_output(["git", "show", f"{PIN}:src/blood/{file}.blood"], cwd=ROOT, text=True)

    idle, room = source("idle"), source("room")
    constants = [line for line in (idle+room).splitlines() if line.startswith(
        ("priv const CROWD_INTERVAL_NS:", "priv const NEVER:"))]
    require(len(constants) == 2, "missing constants")
    helper = function(watcher(room, True), "next_age")
    no_move = change(change(helper, "next_age", "no_move"), "moved + 400000000 > due", "false")
    no_floor = change(change(helper, "next_age", "no_floor"), "first + CROWD_INTERVAL_NS > due", "false")
    code = ["namespace wire", *constants, helper, no_move, no_floor, 'test "eligibility clock" {']
    points = sorted(set(boundaries()))
    move, floor = 0, 0
    for (n, s, m, f), due in zip(points, prove(points), strict=True):
        args = f"{n}, {s}, {m}, {f}"
        code.append(f"    assert next_age({args}) == {due}")
        for label, altered in (("no_move", max(s+600*MS, f+100*MS) if m and m >= s else None),
                               ("no_floor", max(s+600*MS, m+400*MS) if m and m >= s else s+100*MS)):
            if altered is not None:
                expected = altered if n < altered < n+100*MS else n+100*MS
                code.append(f"    assert {label}({args}) == {expected}")
                move += int(label == "no_move" and expected != due)
                floor += int(label == "no_floor" and expected != due)
    require(move and floor, "missing control")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        (root/"package.blood").write_text(source("package"))
        (root/"check.blood").write_text("\n".join([*code, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=root, check=True)
    print(len(points), "cases, no_move changed", move, "no_floor changed", floor)


if __name__ == "__main__":
    check()
