"""Replay three writable notification orders inside the native Blood code."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .build import edit, prepare, POLICIES

MUTANTS = {"none": "pass 0\npass 1\npass 2\n",
           "skip": "miss 0\n", "drop": "pass 0\nmiss 1\n", "rewind": "pass 0\nmiss 1\n"}


def build(tree, name, fault):
    prepare(tree, name)
    wire = tree / "src/blood"
    # Put the replay next to the private Acceptor constructor.
    harness = Path(__file__).with_suffix(".blood").read_text().removeprefix("namespace wire")
    (wire / "main.blood").write_text("namespace wire\n")
    with (wire / "shutdown.blood").open("a") as out:
        out.write(harness)
    idle = wire / "idle.blood"
    edit(idle,
         ("    while sent < total {", "    let turn: u64 = 0\n    while sent < total {\n        turn += 1"),
         ("try std.sys.Net.send_vectored2(peer, first[sent..first.len], body)",
          "try offer(listener, place, turn, first[sent..first.len])"))
    if fault == "skip":
        edit(idle, ("                    looked = true\n                    continue",
                    "                    looked = true"))
    elif fault == "rewind":
        edit(idle, ("    rest.sent = sent", "    rest.sent = 0"))
    elif fault == "drop":
        edit(wire / "room.blood", ("if space { table.space[place] = true }",
                                    "if space { table.space[place] = false }"))
    for command in (["check"], ["build", "-o", "wake"]):
        subprocess.run(["blood", *command], cwd=wire, check=True)


def verify(tree, name, fault):
    proc = subprocess.run([tree / "src/blood/wake"], text=True, stdout=subprocess.PIPE, timeout=10)
    if proc.returncode != int(fault != "none") or proc.stdout != MUTANTS[fault]:
        raise RuntimeError((fault, proc.returncode, proc.stdout))
    print(name, fault, proc.stdout.splitlines(), flush=True)


if __name__ == "__main__":
    for name, fault in ([(name, "none") for name in POLICIES] +
                        [("park", fault) for fault in MUTANTS if fault != "none"]):
        with TemporaryDirectory() as directory:
            tree = Path(directory) / "test"
            build(tree, name, fault)
            verify(tree, name, fault)
