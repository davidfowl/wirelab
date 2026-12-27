"""Stop between lifting a buffered upload from a seat and publishing its worker slot."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import time

from evidence import rattle_probe as native
from tests.library.outcomes import Server, POST, FIXED, EXPECT, read_head, read_ok

BASE = "da78d377"
GRACE_MS = 1500


def build(work, base, graph_path, stock):
    graph = json.loads(graph_path.read_text())
    runpy.run_path(str(native.ROOT / "evidence/check-rattle-plan.py"))["audit"](graph, native.PROJECT)
    native.prepare(work, base.resolve())
    shutil.copytree(native.PROJECT / "checks", work / "checks")

    def source(name):
        if stock:
            return subprocess.check_output(
                ["git", "show", f"{BASE}:src/rattle/src/{name}"], cwd=native.ROOT, text=True)
        return (work / "src" / name).read_text()

    room = source("room.rs")
    room = native.replace(room, "    unsent: AtomicU64,", """    unsent: AtomicU64,
    released: Mutex<bool>,
    resume: Condvar,""")
    room = native.replace(room, "unsent: AtomicU64::new(0),", """unsent: AtomicU64::new(0),
            released: Mutex::new(false), resume: Condvar::new(),""")
    room = native.replace(room, "        Some(guest)\n    }\n\n    // Returns the connection if the kernel", """        drop(inside);
        if guest.upload.is_some() {
            let gate = self.released.lock().unwrap();
            if !*gate {
                println!("taken");
                drop(self.resume.wait_while(gate, |open| !*open).unwrap());
            }
        }
        Some(guest)
    }

    pub(super) fn release_probe(&self, decision: &str) {
        let mut gate = self.released.lock().unwrap();
        if !*gate {
            println!("{decision}");
            *gate = true;
            self.resume.notify_all();
        }
    }

    // Returns the connection if the kernel""")
    room = native.replace(room, "\n        let refused = inside.seat(guest,", """
        let upload = guest.upload.is_some();
        let refused = inside.seat(guest,""")
    room = native.replace(room, "        if deadline < inside.wake", """        if upload && refused.is_none() { println!("parked"); }
        if deadline < inside.wake""")
    stop = source("shutdown.rs")
    stop = native.replace(stop, "                        Some(left)", """                        shared.room.release_probe("waiting");
                        Some(left)""")
    stop = native.replace(stop, "        shared.room.settle(&report);", """        shared.room.settle(&report);
        shared.room.release_probe("retired");""")
    (work / "src/room.rs").write_text(room)
    (work / "src/shutdown.rs").write_text(stop)
    native.build(work, graph)


def exercise(binary, finish):
    command = [str(binary.resolve()), "--outcomes-buffered"]
    with Server(command, grace=GRACE_MS) as host, host.connect(POST % b"/ok" + FIXED + EXPECT + b"\r\nab") as peer:
        read_head(peer, 100)
        host.expect("parked")
        peer.sendall(b"c")
        host.expect("taken")
        start = time.monotonic()
        host.tell("stop")
        decision = host.next()
        if decision not in ("waiting", "retired"):
            raise AssertionError(decision)
        host.expect("parked")
        if decision == "retired":
            # The old listener exited before the request could finish.
            # The process owns the socket until the adapter returns.
            host.wait_stopped("Drained")
            assert peer.recv(1) == b""
        elif finish:
            peer.sendall(b"d")
            read_ok(peer)
            assert peer.recv(1) == b""
            host.wait_stopped("Drained", "Completed")
        else:
            host.wait_stopped("TimedOut", "Cancelled")
            assert peer.recv(1) == b""
        elapsed = round((time.monotonic() - start) * 1000, 2)
        if decision == "waiting":
            if finish and elapsed >= GRACE_MS:
                raise AssertionError("completed upload waited until grace")
            if not finish and not GRACE_MS <= elapsed < GRACE_MS + 1000:
                raise AssertionError("unfinished upload outside grace and observer allowance")
        return dict(finish=finish, decision=decision, elapsed_ms=elapsed,
                    sha256=hashlib.sha256(binary.read_bytes()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--base", type=Path, help="native Bazel execution root")
    parser.add_argument("--graph", type=Path, help="audited action graph including handler_checks")
    args = parser.parse_args()
    if not __debug__ or bool(args.base) != bool(args.graph):
        parser.error("requires assertions and either both build arguments or neither")
    for version in ("stock", "changed"):
        work = args.work / version
        if args.base:
            build(work, args.base, args.graph, version == "stock")
        binary = work / "probe"
        verdict = work / native.OUT / "handler_checks.verdict"
        if binary.read_bytes() != verdict.read_bytes():
            raise ValueError("adapter differs from the native verdict")
        for finish in (True, False):
            row = exercise(binary, finish)
            print(json.dumps(dict(build=version, **row)), flush=True)
            if row["decision"] != ("retired" if version == "stock" else "waiting"):
                raise AssertionError("expected only the original build to drain early")


if __name__ == "__main__":
    main()
