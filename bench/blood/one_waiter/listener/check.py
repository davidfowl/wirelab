"""Connect the existing seat and turn proofs to the uninstrumented listener."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window.watch.boundary import function, LIB
from tests.server.admission.handover.window.watch.batch.departures.boundary import budgets
from ...return_seat import build, decision
from ..replay import MS, PINS, projection, read, require, sockets

HERE = Path(__file__).parent
NEW = "74f285fee6857aaa708cc5e736cb1ad87e29a43e85074e5cdf98b888ca506420"


def source():
    idle = (LIB/"idle.blood").read_text()
    room = (LIB/"room.blood").read_text()
    require(function(idle, "allow_claim") == decision.HELPER.strip(), "worker decision drift")
    worker = function(idle, "hand_over")
    snapshot = ("    let observed = listener.room.table.with { table => table.departures }\n"
                "    if !is_full(listener) { return false }\n" + build.CHECK)
    require(worker.count(snapshot) == 1 and worker.endswith(build.COMMIT + "\n}"),
            "worker observation or locked claim drift")
    require(worker.index(snapshot) < worker.index("try arrived(") < worker.index(build.COMMIT),
            "worker read outside observation")
    require("table.departures += 1\n    leave_place(listener, place)" in function(room, "vacate"),
            "departure publication drift")
    turn = function(room, "make_room")
    require("for _ in 0..retirement_budget(eligible)" in turn and
            "if table.departures != observed + filled || !is_full(listener)" in turn,
            "turn budget or departure guard drift")
    decision.main()
    [limit] = [s for s in room.splitlines() if s.startswith("priv const ACCEPT_BATCH:")]
    lines = ["namespace wire", limit, function(room, "retirement_budget"),
             'test "eligible share capped at the accept batch" {']
    counts = sorted({0, 1, 7, 8, 15, 16, 24, 16384} |
                    {8*n+d for n in range(1, 68) for d in (-1, 0, 1)})
    for count, expected in zip(counts, budgets(counts), strict=True):
        lines.append(f"    assert retirement_budget({count}) == {expected}")
    with TemporaryDirectory() as tmp:
        Path(tmp, "package.blood").write_bytes((LIB/"package.blood").read_bytes())
        Path(tmp, "budget.blood").write_text("\n".join([*lines, "}", ""]))
        subprocess.run(["blood", "test", "--engine", "native", "--release"], cwd=tmp, check=True)
    print(len(counts), "native budgets matched Lean")


def replay():
    projected = projection()
    plan = [("stock", 24, 1)] + [("new", s, w) for s in (8, 16, 24) for w in range(3)]
    for label, arm in (("stock", "stock"), ("new", "new"), ("independent", "new")):
        [row] = read(HERE/f"{label}-guard.jsonl")
        check(row, arm, 24, 1, projected)
    for label, order in (("forward", plan), ("independent-reverse", plan[::-1])):
        data = read(HERE/f"{label}.jsonl")
        for row, (arm, slots, waiting) in zip(data, order, strict=True):
            require(row["arm"] == arm, "order")
            check(row, arm, slots, waiting, projected)
        current = [r for r in data if r["arm"] == "new"]
        worst = max(c-a for r in current for a, _, c in r["stamps"])
        print(label, sum(r["reused"] for r in current), "reused, worst ms", worst/MS)


def check(row, arm, slots, waiting, projected):
    sockets(row, slots, waiting)
    stock = arm == "stock"
    require(row["sha256"] == (PINS["stock"] if stock else NEW), "listener")
    require(row["client_ns"] > 0, "missing client clock")
    retired = projected[slots, waiting]["stock" if stock else "refill"]
    require(len(row["closed"]) == retired, "unexpected displacement")
    if stock:
        require(retired > waiting, "stock failure lost")
        print("FAIL stock", retired, "closed for", waiting)
    else:
        require(retired == waiting and row["reused"] == slots, "reuse")


if __name__ == "__main__":
    replay()
    source()
