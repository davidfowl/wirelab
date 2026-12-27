"""Pause a native accept after the syscall and before publication (#276)."""
import argparse
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import runpy
import shutil
import signal
from unittest.mock import patch

from evidence import rattle_probe as native
from ..blood import run as supervisor
from .run import Activation


def instrument(room, control):
    room = native.replace(room, "    accepting: AtomicU64,", """    accepting: AtomicU64,
    released: Mutex<bool>,
    resume: Condvar,""")
    room = native.replace(room, "accepting: AtomicU64::new(0),", """accepting: AtomicU64::new(0),
            released: Mutex::new(false), resume: Condvar::new(),""")
    accepted = "            let Some(next) = accept() else { return last; };"
    room = native.replace(room, accepted, accepted + """
            if self.preparable && next.is_ok() {
                let gate = self.released.lock().unwrap();
                println!("accepted");
                drop(self.resume.wait_while(gate, |open| !*open).unwrap());
            }""")
    decision = "self.accepting.load(ORDER) == 0 && self.holding.load(ORDER) == 0 && self.is_empty()"
    room = native.replace(room, decision, """let returned = """ + decision + """;
        if !returned { self.release_probe("waiting"); }
        returned
    }

    fn release_probe(&self, decision: &str) {
        if !self.preparable { return; }
        let mut gate = self.released.lock().unwrap();
        if !*gate {
            assert_eq!(self.accepting.load(ORDER), 1);
            assert_eq!(self.holding.load(ORDER), 0);
            assert!(self.is_empty());
            println!("{decision}");
            *gate = true;
            self.resume.notify_all();
        }""")
    # On premature retirement wait until stop has actually closed both gates.
    room = native.replace(room, "        inside.stopping = true;", """        inside.stopping = true;
        self.release_probe("retired");""")
    if control:
        room = native.replace(room, "self.accepting.load(ORDER) == 0 && ", "")
    return room


def build(work, graph, base, control):
    native.prepare(work, base.resolve())
    shutil.copytree(native.PROJECT / "checks", work / "checks")
    room = work / "src/room.rs"
    room.write_text(instrument(room.read_text(), control))
    native.build(work, graph, entry="activation")


def exercise(binary, control):
    decision = "retired" if control else "waiting"

    class Barrier(Activation):
        def expect(self, word):
            # The adapter and worker may signal in either order. Send prepare
            # only once the old worker has won accept and reached the barrier.
            if self.who == "o" and word in ("go", "prepared"):
                seen = {self.proc.stdout.readline().strip() for _ in range(2)}
                marker = "accepted" if word == "go" else decision
                supervisor.require(seen == {word, marker}, f"expected {word} and {marker}, got {seen}")
            else:
                super().expect(word)

        def command(self, word, reply):
            # Reuse the no-reply checks for the control. Both arms send
            # prepare. "expire" only observes the library's actual stop.
            if self.who == "o" and word == "stop":
                super().command("prepare", "prepared")
                word = "expire"
            super().command(word, reply)

    output = io.StringIO()
    with patch.object(supervisor, "Blood", Barrier), redirect_stdout(output), \
         patch.dict(supervisor.CASES, {"direct-overlap": supervisor.PREPARE_MS}):
        supervisor.exercise(binary, "direct-overlap" if control else "overlap")
    row = json.loads(output.getvalue())
    row.update(case="transfer", control=control, decision=decision,
               sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--base", type=Path, help="native Bazel execution root")
    parser.add_argument("--graph", type=Path, help="audited action graph including activation")
    args = parser.parse_args()
    if not __debug__ or bool(args.base) != bool(args.graph):
        parser.error("requires assertions and either both build arguments or neither")
    if args.graph:
        graph = json.loads(args.graph.read_text())
        runpy.run_path(str(native.ROOT / "evidence/check-rattle-plan.py"))["audit"](graph, native.PROJECT)
    signal.signal(signal.SIGALRM, supervisor.timeout)
    for control in (False, True):
        work = args.work / ("control" if control else "stock")
        if args.graph:
            build(work, graph, args.base, control)
        binary = (work / "probe").resolve(strict=True)
        if binary.read_bytes() != (work / native.OUT / "activation.verdict").read_bytes():
            raise ValueError("activation probe differs from its native verdict")
        signal.alarm(3 * supervisor.WAIT)
        try:
            exercise(binary, control)
        finally:
            signal.alarm(0)
