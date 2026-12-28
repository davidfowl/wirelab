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
WATCH, LIMITS = "src/blood/room.blood", "src/blood/limits.blood"
RATTLE, ROOM = "src/rattle/src/phase.rs", "src/rattle/src/room.rs"
WAITED, EARLY = "a new client waited", "closed while nobody waited"
NEWEST = "the connection idle for the shortest time was closed"
# #350. After 100 requests a next request that is already here no longer keeps the slot.
KEPT, HASTY = "s after a client had its share", "closed after ["
CHANGES = {
    "csharp": {
        "retire after 10 ms": (CSHARP, "IntervalMs = 100;", "IntervalMs = 10;", "idle connection retired early"),
        "never close an idle connection": (CSHARP, "if (HasWaiter()) CloseLongestIdle();", "if (HasWaiter()) { }", WAITED),
        "do not look for a waiting client": (CSHARP, "listener.Poll(0, SelectMode.SelectRead)", "(listener.Poll(0, SelectMode.SelectRead) || true)", EARLY),
        "close the shortest idle first": (CSHARP, "a.Since.CompareTo(b.Since)", "b.Since.CompareTo(a.Since)", NEWEST),
        "keep an early client to the limit": ("src/csharp/ServerOptions.cs", "FairRequests = 100;", "FairRequests = 1000;", KEPT),
        "give up an early client at once": ("src/csharp/ServerOptions.cs", "FairRequests = 100;", "FairRequests = 1;", HASTY),
        "treat a partial request as idle": (WIRE, "!active && phase ==", "phase ==", None),
    },
    "blood": {
        "retire after 10 ms": (BLOOD, "CROWD_INTERVAL_NS: u64 = 100000000", "CROWD_INTERVAL_NS: u64 = 10000000", "idle connection retired early"),
        "never close an idle connection": (WATCH, "if full && now >= state.crowd {", "if false && full && now >= state.crowd {", WAITED),
        "do not look for a waiting client": (
            WATCH, " || !has_queued_peer(listener) {", " {",
            WATCH, "        if !has_queued_peer(listener) { return }", "", EARLY),
        "close the shortest idle first": (
            WATCH, "eligible_idle(guest, now, quiet) && guest.since < since",
            "eligible_idle(guest, now, quiet) && (found is .None || guest.since > since)", NEWEST),
        "reuse demand after a refill": (
            WATCH, "        if !has_queued_peer(listener) { return }", "",
            "extra retirement for one waiter"),
        "forget the handover": (
            WATCH, "now - since < 600000000", "now - since < CROWD_INTERVAL_NS", "lost returning GET"),
        "protect for a whole second": (
            WATCH, "now - since < 600000000", "now - since < QUIET_NS", "second waiter exceeded deadline"),
        # Raising the budget alone no longer displaces extra peers. Recreate
        # the old fault by spending the entire table on the first queue poll.
        "close them all": (
            WATCH, "0..retirement_budget(eligible)", "0..eligible",
            WATCH, "if table.departures != observed + filled || !is_full(listener) ||",
            "if table.departures != observed + filled ||",
            WATCH, "(move job, table.vacant.len() == 1)", "(move job, table.vacant.len() != 0)",
            WATCH, "        accept_some(listener, options, mut state, 1)\n        if !is_full(listener) { return }",
            "", "connections for one client"),
        "keep an early client to the limit": (LIMITS, "FAIR_REQUESTS: u64 = 100\n", "FAIR_REQUESTS: u64 = 1000\n", KEPT),
        "give up an early client at once": (LIMITS, "FAIR_REQUESTS: u64 = 100\n", "FAIR_REQUESTS: u64 = 1\n", HASTY),
        "treat a partial request as idle": (BLOOD, "closed to make room.\n        visit.since = NEVER", "closed to make room.\n        visit.since = std.sys.Clock.now()", None),
        "never close the poller": (BLOOD, "    defer { let _ = try std.sys.Poll.close(mut poll) }\n    std.sys.Poll.register_fd(mut poll, fd.borrow()",
            "    std.sys.Poll.register_fd(mut poll, fd.borrow()", "after a full listener"),
    },
    # Rattle holds a client before it closes anything, so it has no way to
    # close a connection for nobody. A connection that has sent a byte is with
    # a worker, where this rule cannot reach it.
    "rattle": {
        # The worker keeps a quiet connection for as long, so change both.
        "retire after 10 ms": (RATTLE, "IDLE_MILLIS: u64 = 100;", "IDLE_MILLIS: u64 = 10;",
            RATTLE, "PROMPT_NANOS: u64 = 100_000_000;", "PROMPT_NANOS: u64 = 10_000_000;", "idle connection retired early"),
        "keep an early client to the limit": (RATTLE, "FAIR_REQUESTS: usize = 100;", "FAIR_REQUESTS: usize = 1000;", KEPT),
        "give up an early client at once": (RATTLE, "FAIR_REQUESTS: usize = 100;", "FAIR_REQUESTS: usize = 1;", HASTY),
        "never close an idle connection": (ROOM, "            self.close(guest, now);\n            return soon.min(guest.deadline);", "            return soon;", WAITED),
        "close the shortest idle first": (ROOM, "guest.since < least", "guest.since > least", NEWEST),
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
            if not edit:
                assert error is None, f"{name}, {change}: {error}"
                continue
            assert error and (expected is None or expected in error), f"{name}, {change}: {error}"
            print(f"{name}: caught {change}: {error}", flush=True)
