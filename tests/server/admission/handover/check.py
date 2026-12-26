"""Check how a full listener ends connections, and that altered builds fail.

    python -m tests.server.admission.handover.check csharp blood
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
}
IDLE, APP = "src/blood/idle.blood", "src/blood/application.blood"
SILENT, EARLY = "a silent close", "a close before 100 ms of service"
NOBODY, CUT = "a close with nobody waiting", "a close ahead of a pipelined request"
CONTROLS = {
    "blood": {
        "close without saying so": (APP, "let encoded = encode_response(mut tx, mut tail, output, req.head_only, req.close,",
                                    "let encoded = encode_response(mut tx, mut tail, output, req.head_only, false,", SILENT),
        "never announce": (IDLE, "if rx.len() != 0 || !is_full(listener) { return false }", "if index < 65536 { return false }", SILENT),
        "announce to newcomers": (IDLE, "if now - began < CROWD_INTERVAL_NS { return false }", "if now < began { return false }", EARLY),
        "do not look for a waiting client": (IDLE, "claim_live(held, now) || !has_queued_peer(listener)", "claim_live(held, now)", NOBODY),
        "ignore a request in the buffer": (IDLE, "if rx.len() != 0 || !is_full(listener)", "if !is_full(listener)", CUT),
    },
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
            for part in (f"src/{name}", f"examples/{name}"):
                shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".blood", "hello"))
            (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
            source = (work / file).read_text()
            if source.count(old) != 1:
                raise ValueError(f"cannot locate {old!r}")
            (work / file).write_text(source.replace(old, new))
            subprocess.run(["blood", "build", "-o", "hello"], cwd=work / f"examples/{name}",
                           check=True, stdout=subprocess.DEVNULL, timeout=180)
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
