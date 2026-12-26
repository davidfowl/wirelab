"""Check that the idle slot test rejects altered C#, Blood and Rattle listeners.

Each altered build must fail with the message its change should cause.
Rattle is built with rustc here, so these runs carry no native verdict."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import idle_slots
from tests.library.consumers import EXAMPLES

CSHARP, WIRE, BLOOD = "src/csharp/IdleSlots.cs", "src/csharp/Wire.cs", "src/blood/idle.blood"
RATTLE = "src/rattle/src/phase.rs"
WAITED, EARLY = "a new client waited", "closed while nobody waited"
NEWEST = "the connection idle for the shortest time was closed"
# Hold a connection that is being given up for 150 ms, longer than one check
# interval. Closing one too many is rare without it: 7 of 968 trials.
SLOWLY = (BLOOD, "    times[index].store(state, .SeqCst)\n",
          "    times[index].store(state, .SeqCst)\n    let gone = std.sys.Clock.now()\n"
          "    while state == GIVEN_UP && std.sys.Clock.now() - gone < 150000000 {}\n")
PASS = "must pass"
CHANGES = {
    "csharp": {
        "retire after 10 ms": (CSHARP, "IntervalMs = 100;", "IntervalMs = 10;", "idle connection retired early"),
        "never close an idle connection": (CSHARP, "if (HasWaiter()) CloseLongestIdle();", "if (HasWaiter()) { }", WAITED),
        "do not look for a waiting client": (CSHARP, "listener.Poll(0, SelectMode.SelectRead)", "(listener.Poll(0, SelectMode.SelectRead) || true)", EARLY),
        "close the shortest idle first": (CSHARP, "a.Since.CompareTo(b.Since)", "b.Since.CompareTo(a.Since)", NEWEST),
        "treat a partial request as idle": (WIRE, "!active && phase ==", "phase ==", None),
    },
    "blood": {
        "retire after 10 ms": (BLOOD, "CROWD_INTERVAL_NS: u64 = 100000000", "CROWD_INTERVAL_NS: u64 = 10000000", "idle connection retired early"),
        "never close an idle connection": (BLOOD, "if full && should_give_up", "if full && false && should_give_up", WAITED),
        "do not look for a waiting client": (BLOOD, "longer < share && has_queued_peer(listener)", "longer < share", EARLY),
        "close the shortest idle first": (BLOOD, "if since < mine ||", "if since > mine ||", NEWEST),
        "close slowly": (*SLOWLY, PASS),
        "close slowly and forget connections already closing": (*SLOWLY, BLOOD, "since < mine || since == GIVEN_UP", "since < mine",
            "connections for one client"),
        "never close the poller": (BLOOD, "    defer { let _ = try std.sys.Poll.close(mut poll) }\n    let previous = slot.idle",
            "    let previous = slot.idle", "after new connections"),
    },
    # A worker holds a client before it closes anything, so Rattle has no
    # way to close a connection for nobody.
    "rattle": {
        "retire after 10 ms": (RATTLE, "IDLE_MILLIS: u64 = 100;", "IDLE_MILLIS: u64 = 10;", "idle connection retired early"),
        "never close an idle connection": (RATTLE, "        if choose() {\n            if let Some(peer) = &peers[index]", "        if choose() && false {\n            if let Some(peer) = &peers[index]", WAITED),
        "close the shortest idle first": (RATTLE, "since < least", "since > least", NEWEST),
        "treat a partial request as idle": (RATTLE, "        slot.resume();\n", "", None),
    },
}


def run(root, name):
    """Build the example in root and return the test's complaint, if any."""
    rustc = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
    build = {"csharp": [["dotnet", "build", "-c", "Release", "--disable-build-servers"]], "blood": [["blood", "build", "-o", "hello"]],
             "rattle": [["mkdir", "bazel-bin"],
                        [*rustc, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"],
                        [*rustc, "--extern", "http11=libhttp11.rlib", "examples/hello.rs", "-o", "bazel-bin/hello"]]}
    for step in build[name]:
        folder = root / ("src/rattle" if name == "rattle" else f"examples/{name}")
        done = subprocess.run(step, cwd=folder, text=True, capture_output=True, timeout=300)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
    command, port = EXAMPLES[name]
    moved = [str(root / part) if "/" in part else part for part in command]
    assert Path(moved[-1]).is_file() and moved != command, "the altered build would not be tested"
    EXAMPLES[name] = moved, port
    try:
        idle_slots.check(name)
    except (AssertionError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        EXAMPLES[name] = command, port


for name in sys.argv[1:] or CHANGES:
    for change, edit in {"nothing": None, **CHANGES[name]}.items():
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "http11"
            for part in ([f"src/{name}/src", f"src/{name}/examples"] if name == "rattle" else [f"src/{name}", f"examples/{name}"]):
                shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", ".blood"))
            for part in ROOT.glob("Directory.*"):
                shutil.copy(part, copy)
            if name == "blood":
                (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
            if edit:
                *edits, expected = edit
                for file, old, new in zip(*[iter(edits)] * 3, strict=True):
                    text = (copy / file).read_text()
                    assert text.count(old) == 1, f"{change}: the original text moved"
                    (copy / file).write_text(text.replace(old, new))
            error = run(copy, name)
            if not edit or expected == PASS:
                assert error is None, f"{name}, {change}: {error}"
                continue
            assert error and (expected is None or expected in error), f"{name}, {change}: {error}"
            print(f"{name}: caught {change}: {error}", flush=True)
