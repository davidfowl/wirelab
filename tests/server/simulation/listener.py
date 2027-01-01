"""Run production slot and shutdown code against a scripted TCP transport."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ALIASES = {"Server.cs": ("Socket", "NetworkStream", "TcpListener"),
           "Wire.cs": ("NetworkStream",),
           "IdleSlots.cs": ("Socket",), "HttpServer.cs": ("Socket",),
           "Endpoints.cs": ("Socket",)}
TYPES = {"Socket": "ScriptedSocket", "NetworkStream": "ScriptedNetworkStream", "TcpListener": "ScriptedListener"}


def prepare(work):
    shutil.copy(ROOT / "global.json", work)
    sources = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", sources, ignore=shutil.ignore_patterns("bin", "obj"))
    for name, aliases in ALIASES.items():
        file = sources / name
        imports = "".join(f"using {alias} = Simulation.{TYPES[alias]};\n" for alias in aliases)
        file.write_text(imports + file.read_text())
    # Workers leave the startup gate in scheduler order. Let the scripted
    # transport record which one received each peer for idle tie breaks.
    server = sources / "Server.cs"
    original = server.read_text()
    call = "listener.AcceptAsync(accepting)"
    if original.count(call) != 1:
        raise ValueError("expected one listener accept")
    # The kernel cannot watch a scripted socket, so use the portable path.
    watch = "SocketWatch.TryOpen(socket)"
    if original.count(watch) != 1:
        raise ValueError("expected one socket watch")
    server.write_text(original.replace(call, "listener.AcceptAsync(index, accepting)").replace(watch, "null"))
    app = sources / "Http11"
    for name in ("ManualClock", "ScriptedStream", "ScheduleContext"):
        shutil.copy(ROOT / "tests/library/csharp" / f"{name}.cs", app)
    for name in ("ListenerTransport", "ListenerSchedules"):
        shutil.copy(HERE / f"{name}.cs", app)
    return app


def run(app, count, failure=None):
    build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                            "-p:OutputType=Exe", "-p:ImplicitUsings=enable", "-v:q"],
                           cwd=app, text=True, capture_output=True, timeout=180)
    if build.returncode:
        raise RuntimeError(build.stdout + build.stderr)
    result = subprocess.run(["dotnet", "bin/Release/net11.0/Http11.dll", str(count)],
                            cwd=app, text=True, capture_output=True, timeout=120)
    if failure is None:
        if result.returncode or f"{count} listener schedules" not in result.stdout:
            raise AssertionError(result.stderr + result.stdout)
        print(result.stdout.strip(), flush=True)
    elif result.returncode != 1 or failure not in result.stderr:
        raise AssertionError(result.stderr + result.stdout)
    else:
        print("Caught", failure, flush=True)


# #145. Replay a watcher tick between the two writes in Release. Restrict
# this scheduling point to the workers held by DelayedBatch. Both orders
# get the same hook, and the regular test runs with no hook at all.
VACANCY = "Interlocked.Decrement(ref taken);"
CLEAR = "slot.Release();"
RELEASE = f"{VACANCY}\n        {CLEAR}"


def release_order(first, second):
    return f"""bool delayed = slot.Peer!.HoldDrain;
        {first}
        if (delayed && HasWaiter()) CloseLongestIdle();
        {second}"""


CONTROLS = (
    ("Server.cs", "new Task[settings.MaxConnections]", "new Task[settings.MaxConnections - 1]",
     "wrong accept capacity"),
    ("Server.cs", "idle.Take(slot, accepted);", "", "idle watcher missed the waiting client"),
    ("IdleSlots.cs", " && listener.Poll(0, SelectMode.SelectRead)", " || listener.Poll(0, SelectMode.SelectRead)", "idle peer lost without a waiter"),
    ("IdleSlots.cs", "if (Peer?.Available > 0) return false;", "", "retired peer with readable input"),
    ("IdleSlots.cs", "if (slots[oldest[i].Index].Close(oldest[i].Since)) count--;",
     "{ slots[oldest[i].Index].Close(oldest[i].Since); count--; }", "readable candidate blocked idle peer"),
    ("IdleSlots.cs", "if (eligible > MaxBatch) continuation = (oldest[^1], cutoff);", "",
     "readable batch stranded waiter at 33 slots"),
    ("IdleSlots.cs", "long cutoff = Math.Min(page?.Cutoff ?? latest, latest);", "long cutoff = latest;",
     "fresh wait entered an unfinished sweep"),
    ("IdleSlots.cs", "int budget = Math.Clamp(eligible / 8, 1, MaxBatch);",
     "int budget = page.HasValue ? MaxBatch : Math.Clamp(eligible / 8, 1, MaxBatch);",
     "too many retirements on the second page"),
    ("IdleSlots.cs", "if (since == Slot.Retiring) return;", "",
     "repeated selection during reads: 30 retired, expected 16"),
    ("Wire.cs", "transport is NetworkStream { DataAvailable: true } or WatchedStream { DataAvailable: true }", "token.IsCancellationRequested",
     "lost queued bytes after idle cancellation"),
    ("Wire.cs", "transport.ReadAsync(ReadWindow, token)", "transport.ReadAsync(ReadWindow, readToken)",
     "lost queued bytes after idle cancellation"),
    ("Wire.cs", "transport.ReadAsync(ReadWindow, token)", "transport.ReadAsync(ReadWindow, CancellationToken.None)",
     "recovery ignored the original deadline or shutdown"),
    ("Wire.cs", "waiting = null;", "",
     "repeated selection during drain: 30 retired, expected 16"),
    ("IdleSlots.cs", RELEASE, release_order(VACANCY, CLEAR), None),
    ("IdleSlots.cs", RELEASE, release_order(CLEAR, VACANCY),
     "repeated selection during release: 15 retired, expected 1"),
    # #264. The rules for a last reply on a full listener.
    ("IdleSlots.cs", "if (clock.GetElapsedTime(slot.Admitted, read) < TimeSpan.FromMilliseconds(IntervalMs)) return false;", "",
     "announced before an interval of service"),
    ("IdleSlots.cs", "if (clock.GetElapsedTime(slot.Admitted, read) < TimeSpan.FromMilliseconds(IntervalMs)) return false;",
     "if (stamps.Milliseconds(read) - stamps.Milliseconds(slot.Admitted) < IntervalMs) return false;", "announced after 99.1 ms of service"),
    # After #350 a peer that has had its share can yield even with input ready.
    ("IdleSlots.cs", "if (!HasWaiter() || !served &&", "if (!served &&", "announced with nobody waiting"),
    ("IdleSlots.cs", "!served && slot.Peer?.Available > 0 || !TryClaim(now)", "!TryClaim(now)", "announced over queued input"),
    ("Server.cs", "(served || pos == end) && idleSlot", "idleSlot", "announced over buffered input"),
    ("IdleSlots.cs", "(held == Free || now - held >= IntervalMs)", "(held == Free || now - held >= 0)", "two announcements for one waiter"),
    ("IdleSlots.cs", "(held == Free || now - held >= IntervalMs)", "(held == Free)", "stuck reply held the claim"),
    ("IdleSlots.cs", "Interlocked.CompareExchange(ref claim, Free, slot.Claim);", "", "claim survived its slot"),
    ("IdleSlots.cs", "Interlocked.CompareExchange(ref claim, Free, now);", "", "an empty sweep kept the claim"),
    ("IdleSlots.cs", "? QuietMs : IntervalMs", "? IntervalMs : IntervalMs", "while replies made room"),
    ("IdleSlots.cs", "? QuietMs : IntervalMs", "? 10 * QuietMs : IntervalMs", "a silent peer kept its slot for over a second"),
    # Keep the LastReply call and remove just the resulting announcement.
    ("Server.cs", "head = head with { Close = true };", "{ }", "wrong announcement on the second GET"),
    ("Server.cs", "deadline.CancelAfter(settings.ShutdownTimeout);",
     "deadline.CancelAfter(settings.ShutdownTimeout + TimeSpan.FromMilliseconds(1));",
     "shutdown deadline missed"),
)


def check_sources(folder):
    missing = []
    for source, old, _, _ in CONTROLS:
        count = (folder / source).read_text().count(old)
        if count != 1:
            missing.append(f"{source}: expected one {old!r}, found {count}")
    if missing:
        raise ValueError("\n".join(missing))


def controls(app):
    for source, old, new, failure in CONTROLS:
        path = app.parent / source
        original = path.read_text()
        if original.count(old) != 1:
            raise ValueError(f"Expected one {old} in {path}")
        path.write_text(original.replace(old, new))
        try:
            run(app, 100, failure)
        finally:
            path.write_text(original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=1000)
    parser.add_argument("--controls", action="store_true", help="also test changed listeners")
    parser.add_argument("--check-sources", action="store_true", help="check all control references without compiling")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("choose a positive schedule count")
    if args.check_sources or args.controls:
        check_sources(ROOT / "src/csharp")
    if args.check_sources:
        raise SystemExit(0)
    with tempfile.TemporaryDirectory() as tmp:
        app = prepare(Path(tmp))
        run(app, args.count)
        if args.controls:
            controls(app)
