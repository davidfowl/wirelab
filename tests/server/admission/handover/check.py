"""Check how a full listener ends connections, and that altered builds fail.

    python -m tests.server.admission.handover.check csharp blood rattle
    python -m tests.server.admission.handover.check blood --controls

The scripted listener in tests/server/simulation covers the C# rules in an
exact order of events. Over real sockets we can only check what clients see.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.library.idle_slots import SLOTS

from .run import trial

ROOT = Path(__file__).resolve().parents[4]
PROGRAMS = {
    "csharp": "examples/csharp/bin/Release/net11.0/Example.dll",
    "blood": "examples/blood/hello",
    "rattle": "src/rattle/bazel-bin/hello",
}
IDLE, APP = "src/blood/idle.blood", "src/blood/application.blood"
ROOM, SESSION = "src/rattle/src/room.rs", "src/rattle/src/lib.rs"
SILENT, EARLY = "a silent close", "a close before 100 ms of service"
NOBODY, CUT = "a close with nobody waiting", "a close ahead of a pipelined request"
ORDER = "a held client lost its turn"
CONTROLS = {
    "blood": {
        "close without saying so": (APP, "let encoded = encode_response(mut tx, mut tail, output, req.head_only, req.close,",
                                    "let encoded = encode_response(mut tx, mut tail, output, req.head_only, false,", SILENT),
        "never announce": (IDLE, "if (!served && rx.len() != 0) || !is_full(listener) { return false }", "if index < 65536 { return false }", SILENT),
        "announce to newcomers": (IDLE, "if now - began < CROWD_INTERVAL_NS { return false }", "if now < began { return false }", EARLY),
        "do not look for a waiting client": (IDLE, "claim_live(held, now) || !has_queued_peer(listener)", "claim_live(held, now)", NOBODY),
        "ignore a request in the buffer": (IDLE, "if (!served && rx.len() != 0) || !is_full(listener)", "if !is_full(listener)", CUT),
    },
    "rattle": {
        "close without saying so": (SESSION, "let mut envelope = response.envelope(close, head_only,", "let mut envelope = response.envelope(close && index == 99, head_only,", SILENT),
        "never announce": (SESSION, "slot.hand_over(|| index + 1 >= FAIR_REQUESTS", "false && slot.hand_over(|| index + 1 >= FAIR_REQUESTS", SILENT),
        "announce to newcomers": (ROOM, "if now.saturating_sub(self.began) < IDLE_MILLIS * MILLI { return false; }", "", EARLY),
        "do not look for a waiting client": (ROOM, "if !waiting || !silent()", "if !silent()", NOBODY),
        "ignore a request in the buffer": (SESSION, "reader.buffer().is_empty() && !ready", "!ready", CUT),
        "count the grace from the arrival of the client": (ROOM, "let least = IDLE_MILLIS + GRACE_MILLIS;", "let least = IDLE_MILLIS;", SILENT),
        "accept past a held client": (ROOM, "                    self.tell(&mut inside);\n                    return last;\n                }\n                self.open", "                    self.tell(&mut inside);\n                    continue;\n                }\n                self.open", ORDER),
    },
}
RUSTC = ["rustc", "--edition=2024", "-A", "warnings"]
BUILDS = {
    "blood": [["blood", "build", "-o", "hello"]],
    "rattle": [["mkdir", "bazel-bin"],
               [*RUSTC, "-O", "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"],
               [*RUSTC, "-O", "--extern", "http11=libhttp11.rlib", "examples/hello.rs", "-o", "bazel-bin/hello"],
               [*RUSTC, "--test", "--crate-name", "http11", "src/lib.rs", "-o", "bazel-bin/tests"]],
}


def violation(phase, row):
    if phase in ("crowded", "first pause"):
        # A noticed EOF happened before sending. Only lost and lost_new
        # count failed sends or reads, on reused and fresh connections.
        if row["lost"] or row["lost_new"] or row["noticed"]:
            return SILENT
        if not row["announced"]:
            return "no close at all"
        # The client starts its clock before the server accepts it.
        if row["shortest_ms"] < 100:
            return EARLY
    elif phase == "full":
        # As many clients as slots, too few requests to reach the limit of 100.
        if row["announced"]:
            return NOBODY
    elif phase == "paired":
        if row["cut"] or row["lost"] or row["lost_new"]:
            return CUT
    else:
        raise ValueError(f"unknown workload {phase}")


def fault(program, slots, *, server=None, change=None):
    """Keep the first failure and the exact trial that produced it."""
    for phase, clients, seconds, slow, seed, batch in (
        ("crowded", 2 * slots, 3, .05, 1, 1),
        ("full", slots, 1.5, 0, 2, 1),
        ("paired", 2 * slots, 1.5, .05, 3, 2),
        # With this seed a client pauses for 234 ms after its first reply, before
        # any reply can make room (#478).
        ("first pause", 2 * slots, 1.5, .05, 12, 1),
    ):
        workload = dict(clients=clients, seconds=seconds, slow=slow, seed=seed, batch=batch)
        row = trial(program, **workload)
        seen = violation(phase, row)
        if seen or change:
            print(json.dumps(dict(server=server, change=change, phase=phase, slots=slots,
                                  workload=workload, observed=row, violation=seen)), flush=True)
        if seen:
            # Keep the original verdict for every loss. Credit a deliberate
            # change only when its specific effect was actually observed.
            if change and seen == SILENT and not (row["lost"] or row["noticed"]):
                raise AssertionError(f"{server}: {change}: only a fresh request was lost")
            if change and seen == CUT and not row["cut"]:
                raise AssertionError(f"{server}: {change}: no close on the first paired reply")
            return seen


def controls(name):
    for change, (file, old, new, expected) in CONTROLS[name].items():
        with TemporaryDirectory() as folder:
            work = Path(folder)
            parts = [f"src/{name}/src", f"src/{name}/examples"] if name == "rattle" else [f"src/{name}", f"examples/{name}"]
            for part in parts:
                shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood", "hello"))
            (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
            source = (work / file).read_text()
            if source.count(old) != 1:
                raise ValueError(f"cannot locate {old!r}")
            (work / file).write_text(source.replace(old, new))
            folder = work / ("src/rattle" if name == "rattle" else f"examples/{name}")
            for step in BUILDS[name]:
                subprocess.run(step, cwd=folder, check=True, stdout=subprocess.DEVNULL, timeout=180)
            if expected == ORDER:
                # Only a unit test can put two held clients in a known order.
                # Losing one can leave the test waiting for it.
                try:
                    done = subprocess.run([folder / "bazel-bin/tests", "held_clients_are_served_in_order"],
                                          capture_output=True, text=True, timeout=30)
                    seen = ORDER if done.returncode and "FAILED" in done.stdout else None
                except subprocess.TimeoutExpired:
                    seen = ORDER
            else:
                seen = fault(str(work / PROGRAMS[name]), SLOTS[name], server=name, change=change)
            if seen != expected:
                raise AssertionError(f"{name}: {change}: saw {seen}, expected {expected}")
            print(f"{name}: caught {change}: {seen}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="+", choices=PROGRAMS)
    parser.add_argument("--controls", action="store_true", help="also require each altered build to fail")
    args = parser.parse_args()
    for name in args.name:
        if seen := fault(str(ROOT / PROGRAMS[name]), SLOTS[name], server=name):
            raise AssertionError(f"{name}: {seen}")
        print(f"{name}: a full listener announced each close, and nobody lost a request", flush=True)
        if args.controls and name in CONTROLS:
            controls(name)


if __name__ == "__main__":
    main()
