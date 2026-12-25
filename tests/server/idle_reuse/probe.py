"""Trace the .NET hello listener through idle expiry without editing the checkout."""
from pathlib import Path
import shutil
import subprocess
import sys

from tests.server.admission.probe import ROOT, instrument


def build(work):
    work = work.resolve()
    shutil.copy(ROOT / "global.json", work)
    app, lib = work / "examples/csharp", work / "src/csharp"
    for path in (app, lib):
        shutil.copytree(ROOT / path.relative_to(work), path, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copy(Path(__file__).with_name("ReuseTrace.cs"), lib / "Http11")
    instrument(lib / "IdleSlots.cs", [
        ("internal Socket? Peer;", "internal Socket? Peer;\n        internal ReuseTrace Trace = null!;"),
    ])
    instrument(lib / "Server.cs", [
        ("using var socket = accepted;", "using var socket = accepted;\n                slot.Trace = new(socket);"),
        ("timeout.CancelAfter(options.HeaderTimeout);", """idleSlot?.Trace.Mark("arm", (long)options.HeaderTimeout.TotalMilliseconds);
                timeout.CancelAfter(options.HeaderTimeout);
                idleSlot?.Trace.Mark("armed");"""),
        ("socket.Shutdown(SocketShutdown.Send);", """slot.Trace.Mark("shutdown");
                    socket.Shutdown(SocketShutdown.Send);
                    slot.Trace.Mark("sent_fin");"""),
        ("catch (Exception ex) when (ex is SocketException or IOException or OperationCanceledException) { }",
         """catch (Exception ex) when (ex is SocketException or IOException or OperationCanceledException)
                {
                    slot.Trace.Mark("exception");
                }
                finally { await slot.Trace.BeforeDispose(socket); }"""),
        ("idle.Release(slot);", "idle.Release(slot);\n                        slot.Trace.Released();"),
    ])
    instrument(lib / "Application.cs", [
        ("var operation = handler!(request, token);",
         'idleSlot?.Trace.Mark("dispatch");\n                var operation = handler!(request, token);'),
        ("connection.Settle(outcome);", """if (outcome == ExchangeOutcome.HeaderTimeout && !connection.active && lifetime.IsCancellationRequested)
                slot?.Trace.Mark("idle_expired");
            connection.Settle(outcome);"""),
    ])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=app, check=True, timeout=180, stdout=sys.stderr)
    return app / "bin/Release/net11.0/Example.dll"
