"""Observe actual C# discard leases after FIN on both .NET 11 socket paths."""
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory

from bench.deployment.footprint.after_drain.eof.instrument import edit
from bench.deployment.footprint.run import child, line
from comparison.boundary.run import receive
from spec.vigil.check import HERE, judge_text

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "bench/deployment/footprint/board/drain/fixture/Probe.cs.in"


def build(tree):
    src = tree / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", src, ignore=shutil.ignore_patterns("bin", "obj"))
    for name in ("Directory.Build.props", "global.json"):
        shutil.copy(ROOT / name, tree)
    server = src / "Server.cs"
    text = server.read_text()
    start = text.index("                    closing.CancelAfter(settings.DrainTimeout);")
    drain = text[start:text.index("\n                }", start)]
    if drain.count("ArrayPool<byte>.Shared.") != 2 or drain.count("stream.ReadAsync(") != 2:
        raise ValueError("review window instrumentation")
    edit(server, drain, "                    Probe.Transport(stream);\n" +
         drain.replace("ArrayPool<byte>.Shared.", "Probe."))
    edit(server, "stream.ReadAsync(Memory<byte>.Empty, closing.Token)",
         "Probe.Observe(stream, Memory<byte>.Empty, closing.Token)")
    edit(server, "stream.ReadAsync(window, closing.Token)",
         "Probe.Observe(stream, window, closing.Token)")
    edit(server, "count == window.Length && socket.Available > 0",
         "count == window.Length && Probe.Queued(socket.Available)")
    project = src / "Http11"
    probe = project / "Probe.cs"
    shutil.copy(FIXTURE, probe)
    edit(probe, "    static async Task Main", """    internal static bool Queued(int count)
    {
        if (count > 0) log.Add("queued");
        return count > 0;
    }

    internal static async ValueTask<int> Observe(Stream stream, Memory<byte> buffer, CancellationToken token)
    {
        if (!buffer.IsEmpty) return await Read(stream, buffer, token);
        if (lease != null) throw new InvalidOperationException("rented across readiness");
        log.Add("waiting");
        // Inject one spurious readiness report. The next positive read
        // is real. The shared probe aborts only once that read suspends.
        if (cancelAt == -2)
        {
            cancelAt = 0;
            log.Add("ready");
            return 0;
        }
        var ready = stream.ReadAsync(buffer, token);
        if (received == cancelAt && !ready.IsCompleted) stop.TrySetResult();
        try
        {
            int result = await ready;
            log.Add("ready");
            return result;
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested)
        {
            log.Add("cancelled");
            throw;
        }
    }

    static async Task Main""")
    edit(project / "Http11.csproj", "<PropertyGroup>", "<PropertyGroup><OutputType>Exe</OutputType>")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"], cwd=project, check=True)
    return project / "bin/Release/net11.0/Http11.dll"


def observe(dll, transport, length, ending):
    cancel = {"eof": -1, "wait": length, "read": -2}[ending]
    with child(["dotnet", dll, transport, str(cancel)]) as proc:
        with socket.create_connection(("127.0.0.1", int(line(proc))), timeout=10) as peer, peer.makefile("rb") as reader:
            for extra in (b"", b"Connection: close\r\n"):
                peer.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n" + extra + b"\r\n")
                receive(reader, 200, b"ok")
            if reader.read(1):
                raise ValueError("expected FIN")
            if length:
                peer.sendall(bytes(length))
            if ending == "eof":
                peer.shutdown(socket.SHUT_WR)
            out, _ = proc.communicate(timeout=12)
            if proc.returncode:
                raise ValueError((transport, length, cancel, proc.returncode))
    events = out.splitlines()
    if events.pop(0) != ("NetworkStream" if transport == "portable" else "WatchedStream"):
        raise ValueError("unexpected socket path")
    return events


def check(events, length, ending):
    marks, total = [], 0
    for i, event in enumerate(events):
        if event.startswith("read 8192 "):
            size = int(event.split()[2])
            if not 0 <= size <= 8192:
                raise ValueError(event)
            total += size
            marks.append("data" if size else "eof")
        elif event == "queued":
            if (i == 0 or events[i - 1] != "read 8192 8192" or i + 1 >= len(events)
                    or not events[i + 1].startswith("read 8192 ") or events[i + 1] == "read 8192 0"):
                raise ValueError(("missing full read or continuation", events))
            marks.append(event)
        else:
            marks.append({"waiting": "waiting", "ready": "ready", "cancelled": "cancelled",
                          "cancel 8192": "cancelled", "rent 8192": "rent", "return True": "freed"}[event])
    suffix = {"wait": ["waiting", "cancelled"], "read": ["rent 8192", "cancel 8192", "return True"],
              "eof": ["read 8192 0", "return True"]}[ending]
    if total != length or events[-len(suffix):] != suffix:
        raise ValueError((length, ending, events))
    return marks + ["done"]


def main():
    if not __debug__:
        raise RuntimeError("enable response checks")
    traces, complete, expected = [], [], []
    continuations = 0
    cases = [(n, end) for n in (0, 1, 8191, 8192, 8193, 16385) for end in ("eof", "wait")]
    cases.append((0, "read"))
    with TemporaryDirectory() as tree:
        dll = build(Path(tree))
        for transport in ("watched", "portable"):
            for length, ending in cases:
                events = observe(dll, transport, length, ending)
                marks = check(events, length, ending)
                continuations += marks.count("queued")
                if ending == "eof":
                    # Use only Drain.valid and its byte total. The older
                    # model's second column assumes one lease per session.
                    reads = [e.split()[2] for e in events if e.startswith("read ")]
                    complete.append(" ".join(["8192", str(length), *reads]))
                    expected.append(str(length))
                scenario = {"eof": 1, "wait": 2, "read": 3}[ending]
                traces.extend([f'trace "{transport} {length} {ending}"',
                               f"  from scenario {scenario} seed 0", "  expect holds"])
                traces.extend(f"  {mark} {i}" for i, mark in enumerate(marks))
    ok, report = judge_text(HERE / "discard_window.vigil", "\n".join(traces) + "\n", "ms")
    if not ok or report.count("every property holds") != 26 or "not judged" in report:
        raise ValueError(report)
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      FIXTURE.parents[1] / "Window.lean"],
                                     input="\n".join(complete) + "\n", text=True, timeout=60)
    if [line.split()[0] for line in result.splitlines()] != expected:
        raise ValueError("Lean byte count mismatch")
    print(f"26 drains matched Vigil, {continuations} queued reads, 12 EOF byte counts matched Lean")


if __name__ == "__main__":
    main()
