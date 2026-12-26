"""Check how a full listener ends connections, and that altered builds fail.

    python -m tests.server.admission.handover.check csharp blood rattle
    python -m tests.server.admission.handover.check blood --controls

The scripted listener in tests/server/simulation covers the C# rules in an
exact order of events. Over real sockets we can only check what clients see.
"""
import argparse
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
PHASE, SESSION = "src/rattle/src/phase.rs", "src/rattle/src/lib.rs"
SILENT, EARLY = "a silent close", "a close before 100 ms of service"
NOBODY, CUT = "a close with nobody waiting", "a close ahead of a pipelined request"
ORDER = "a newer client served before a held one"
CONTROLS = {
    "blood": {
        "close without saying so": (APP, "let encoded = encode_response(mut tx, mut tail, output, req.head_only, req.close,",
                                    "let encoded = encode_response(mut tx, mut tail, output, req.head_only, false,", SILENT),
        "never announce": (IDLE, "if rx.len() != 0 || !is_full(listener) { return false }", "if index < 65536 { return false }", SILENT),
        "announce to newcomers": (IDLE, "if now - began < CROWD_INTERVAL_NS { return false }", "if now < began { return false }", EARLY),
        "do not look for a waiting client": (IDLE, "claim_live(held, now) || !has_queued_peer(listener)", "claim_live(held, now)", NOBODY),
        "ignore a request in the buffer": (IDLE, "if rx.len() != 0 || !is_full(listener)", "if !is_full(listener)", CUT),
    },
    "rattle": {
        "close without saying so": (SESSION, "let Some(envelope) = response.envelope(close, head_only,", "let Some(envelope) = response.envelope(close && index == 99, head_only,", SILENT),
        "never announce": (SESSION, "slot.hand_over(shutdown::queued, silent)", "{ let _ = (slot, silent); false }", SILENT),
        "announce to newcomers": (PHASE, "if now.saturating_sub(self.began) < IDLE_MILLIS * 1_000_000 { return false; }", "", EARLY),
        "do not look for a waiting client": (PHASE, "if !waiting || !silent()", "if !silent()", NOBODY),
        "ignore a request in the buffer": (SESSION, "reader.buffer().is_empty() && matches!", "matches!", CUT),
        "let newer clients overtake": (PHASE, "if self.holding.load(ORDER) == 0 && self.take()", "if self.take()", ORDER),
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


def fault(program, slots):
    """Return the first rule that clients saw broken."""
    # Every client pauses for less than a second, so replies keep making room
    # and no connection is silent for long enough to lose it without warning.
    crowded = trial(program, 2 * slots, 3, .05, 1)
    if crowded["lost"] or crowded["lost_new"] or crowded["noticed"]:
        return SILENT
    if not crowded["announced"]:
        return "no close at all"
    # The client starts its clock before the server accepts it.
    if crowded["shortest_ms"] < 100:
        return EARLY
    # As many clients as slots, and too few requests to reach the limit of 100.
    if trial(program, slots, 1.5, 0, 2)["announced"]:
        return NOBODY
    paired = trial(program, 2 * slots, 1.5, .05, 3, batch=2)
    if paired["cut"] or paired["lost"] or paired["lost_new"]:
        return CUT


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
                done = subprocess.run([folder / "bazel-bin/tests", "held_clients_get_slots_in_order"],
                                      capture_output=True, text=True, timeout=60)
                seen = ORDER if done.returncode and "FAILED" in done.stdout else None
            else:
                seen = fault(str(work / PROGRAMS[name]), SLOTS[name])
            if seen != expected:
                raise AssertionError(f"{name}: {change}: saw {seen}, expected {expected}")
            print(f"{name}: caught {change}: {seen}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="+", choices=PROGRAMS)
    parser.add_argument("--controls", action="store_true", help="also require each altered build to fail")
    args = parser.parse_args()
    for name in args.name:
        if seen := fault(str(ROOT / PROGRAMS[name]), SLOTS[name]):
            raise AssertionError(f"{name}: {seen}")
        print(f"{name}: a full listener announced each close, and nobody lost a request", flush=True)
        if args.controls and name in CONTROLS:
            controls(name)


if __name__ == "__main__":
    main()
