"""Compile scheduling hooks into disposable copies of the C# library and example."""
import shutil
import subprocess
from pathlib import Path

from tests.server.admission.probe import DISPATCH, HERE, REPLIED, ROOT, instrument


def build(work: Path, *, short_timer=False, handover=False) -> Path:
    work = work.resolve()
    app, lib = work / "examples/csharp", work / "src/csharp"
    shutil.copy(ROOT / "global.json", work)
    for folder in (app, lib):
        shutil.copytree(ROOT / folder.relative_to(work), folder,
                        ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(HERE / "BusyTrace.cs", lib / "Http11")
    instrument(app / "Program.cs", [
        ("var options = new ServerOptions", """if (!OperatingSystem.IsLinux() || System.Diagnostics.Stopwatch.Frequency != 1_000_000_000)
    throw new PlatformNotSupportedException("Need Linux monotonic nanoseconds");
var options = new ServerOptions"""),
        ("Port = args.Length", """MaxConnections = int.Parse(args[1]),
    Port = args.Length"""),
        ("MaxConnectionsPerAddress = args.Length < 2 ? 0 : int.Parse(args[1])", "MaxConnectionsPerAddress = 0"),
    ])
    # Wait below exposes the same sample used to compute the stamp.
    # Fail on drift in the time source, rounding or policy used by Lean.
    clock = "internal long Now() => Milliseconds(provider.GetTimestamp());"
    interval = "const int IntervalMs = 100;"
    # #341. A finished response can notice the backlog before the
    # periodic watcher. Distinguish their polls in the private log.
    if handover:
        instrument(lib / "IdleSlots.cs", [
            ("if (!HasWaiter() || !served && slot.Peer?.Available > 0 || !TryClaim(now)) return false;",
             """if (!HasWaiter()) return false;
            Console.Error.WriteLine($"busy {System.Diagnostics.Stopwatch.GetTimestamp()} -1 0 handover 0 0");
            if (!served && slot.Peer?.Available > 0 || !TryClaim(now)) return false;"""),
        ])
    instrument(lib / "IdleSlots.cs", [
        (clock, clock + """
        internal long Sample(out long ns)
        {
            if (provider != TimeProvider.System) throw new InvalidOperationException("Unexpected clock");
            ns = provider.GetTimestamp();
            return Milliseconds(ns);
        }"""),
        # #120. Only the negative control changes the interval. The
        # observer and its 100-tick rule are identical for both builds.
        (interval, "const int IntervalMs = 10;" if short_timer else interval),
        ("internal Socket? Peer;", "internal Socket? Peer;\n        internal BusyTrace Trace = null!;"),
        ("Volatile.Write(ref since, stamps.Now());", """long stamp = stamps.Sample(out long ns);
            Volatile.Write(ref since, stamp);
            Trace.Mark(ns, stamp);"""),
        ("internal bool Close(long seen)", "internal bool Close(long seen, long scan)"),
        ("if (Peer?.Available > 0) return false;", """int bytes = Peer?.Available ?? 0;
                if (bytes > 0)
                {
                    Trace.Readable(bytes, seen);
                    return false;
                }"""),
        ("if (Interlocked.CompareExchange(ref since, Retiring, seen) != seen) return false;", """var trace = Trace;
            trace.Candidate(seen, scan);
            long previous = Interlocked.CompareExchange(ref since, Retiring, seen);
            trace.Log(previous == seen ? "retire" : "reject", seen, previous);
            if (previous != seen) return false;"""),
        ("using (read) read!.Cancel();", "trace.BeforeCancel(); using (read) read!.Cancel(); trace.Cancelled();"),
        ("Peer?.Shutdown(SocketShutdown.Receive);", 'Peer?.Shutdown(SocketShutdown.Receive); Trace.Log("shutdown");'),
        (".Close(oldest[i].Since)", ".Close(oldest[i].Since, now)"),
        ("if (HasWaiter()) CloseLongestIdle();", """if (HasWaiter())
                {
                    Console.Error.WriteLine($"busy {System.Diagnostics.Stopwatch.GetTimestamp()} -1 0 queued 0 0");
                    CloseLongestIdle();
                }"""),
    ])
    # Gate the worker before its first socket operation. A zero-byte
    # readiness signal cannot produce a data or EOF observation (#296).
    ready = "var ready = transport.ReadAsync(Memory<byte>.Empty, readToken);"
    # #331. Fill now chooses the client or server receive in one await.
    # Observe the completed result and keep TakeLate in its original place.
    read = """end = await (late is not null && input.Length == 0
                ? late.ReadAsync(transport, readToken) : transport.ReadAsync(ReadWindow, readToken));"""
    instrument(lib / "Wire.cs", [
        (ready, "await waiting.Trace.BeforeRead();\n                " + ready),
        (read, read + "\n            if (waiting is not null) await waiting.Trace.Read(end);"),
        # #157. Log the additional receive separately from a completed idle
        # read. Keep #151's shutdown marker after the last empty sample.
        ("end = await transport.ReadAsync(ReadWindow, token);", """{
                end = await transport.ReadAsync(ReadWindow, token);
                retiring.Trace.Log("recheck_read", end);
                if (end != 0) await retiring.Trace.Read(end);
            }"""),
        ("retiring.EndIdleRead();", '{ retiring.Trace.Log("read_cancel"); retiring.EndIdleRead(); }'),
        ("waiting?.Resume();", "waiting?.Resume(); waiting?.Trace.Resumed();"),
    ])
    # Record even the response that ends this socket. Preserve the
    # original short-circuit and await the application exactly once.
    completed = REPLIED + '\n                idleSlot?.Trace.Log("replied");'
    if handover:
        completed = """bool reuse = await response;
                idleSlot?.Trace.Log("replied", head.Close ? 1 : 0);
                if (!reuse) return;"""
    instrument(lib / "Server.cs", [
        ("try { await Serve(accepted); }", """slot.Trace = new BusyTrace(index, accepted);
                slot.Trace.Log("accept");
                try { await Serve(accepted); }"""),
        ("idle.Release(slot);", 'idle.Release(slot);\n                        slot.Trace.Log("release");'),
        ("socket.Shutdown(SocketShutdown.Send);", 'socket.Shutdown(SocketShutdown.Send); slot.Trace.Log("close");'),
        (DISPATCH, 'idleSlot?.Trace.Log("respond");\n                ' + DISPATCH),
        (REPLIED, completed),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300)
    return app / "bin/Release/net11.0/Example.dll"
