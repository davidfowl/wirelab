"""Observe actual FIN, drain reads and pool calls in a disposable listener."""
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory

from comparison.boundary.run import receive
from ...after_drain.eof.instrument import edit
from ...run import child, line

HERE = Path(__file__).parent
PIN = "94f36137c2de2d5926f0dd1ca7884e75f82a370e"


def build(tree, small):
    archive = subprocess.check_output(["git", "archive", PIN, "src/csharp", "global.json", "Directory.Build.props"])
    subprocess.run(["tar", "-x"], cwd=tree, input=archive, check=True)
    if small:
        subprocess.run(["git", "apply", "-"], cwd=tree, input=(HERE / "small.patch").read_bytes(), check=True)
    src = tree / "src/csharp"
    server = src / "Server.cs"
    text = server.read_text()
    start = text.index("                    closing.CancelAfter(settings.DrainTimeout);")
    drain = text[start:text.index("\n                }", start)]
    for key in ("ArrayPool<byte>.Shared.Rent(", "ArrayPool<byte>.Shared.Return(", "stream.ReadAsync("):
        if drain.count(key) != 1 + small:
            raise ValueError("review drain probe")
    edit(server, drain, "                    Probe.Transport(stream);\n" +
         drain.replace("ArrayPool<byte>.Shared.", "Probe.").replace("stream.ReadAsync(", "Probe.Read(stream, "))
    project = src / "Http11"
    shutil.copyfile(HERE / "fixture/Probe.cs.in", project / "Probe.cs")
    edit(project / "Http11.csproj", "<PropertyGroup>", "<PropertyGroup><OutputType>Exe</OutputType>")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"], cwd=project, check=True)
    return project / "bin/Release/net11.0/Http11.dll"


def trace(name, events, switch, cancel):
    # Preserve order and the terminal read of each lease. Intermediate
    # positive reads on the final array are checked separately against Lean.
    marks = []
    for event in events:
        action, *args = event.split()
        if action == "rent":
            marks.append("first" if switch and args[0] == "256" else "rent")
        elif action == "return":
            marks.append("returned" if switch and "returned" not in marks else "freed")
        elif action == "cancel":
            marks.append("cancelled")
        elif action == "read":
            if args[1] == "0":
                marks.append("eof")
            elif switch and args[0] == "256":
                marks.append("positive")
        else:
            raise ValueError(event)
    scenario = 1 + 2 * switch + cancel
    lines = [f'trace "{name}"', f"  from scenario {scenario} seed 0", "  expect holds"]
    lines.extend(f"  {m}(1) {i}" for i, m in enumerate(marks))
    return "\n".join(lines) + "\n"


def judge(records):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "drain.trace"
        path.write_text("".join(records))
        out = subprocess.check_output(["vigil/bin/vigil", "judge", "spec/vigil/drain_window.vigil",
                                       path, "--unit", "ms"], text=True, timeout=60)
        assert sum(row.startswith("ok   ") for row in out.splitlines()) == len(records) and "not judged" not in out
        print(len(records), "lease sequences matched Vigil")


def check(dll, small, transport, length, cancel):
    cmd = ["dotnet", dll, transport, str(length if cancel else -1)]
    with child(cmd) as proc:
        with socket.create_connection(("127.0.0.1", int(line(proc))), timeout=10) as peer, peer.makefile("rb") as reader:
            for close in (False, length > 0 or cancel):
                peer.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\n" +
                             (b"Connection: close\r\n" if close else b"") + b"\r\n")
                receive(reader, 200, b"ok")
            if not length and not cancel:
                peer.shutdown(socket.SHUT_WR)
            assert reader.read(1) == b""
            if length:
                peer.sendall(bytes(length))
                if not cancel:
                    peer.shutdown(socket.SHUT_WR)
            out, _ = proc.communicate(timeout=12)
            assert proc.returncode == 0, proc.returncode
    events = out.splitlines()
    assert events.pop(0) == ("NetworkStream" if transport == "portable" else "WatchedStream")
    name = f'{"small" if small else "stock"} {transport} {length} {"abort" if cancel else "EOF"}'
    record = trace(name, events, small and length > 0, cancel)
    sizes, reads = [], []
    for size in ([256] if small else []) + ([8192] if not small or length else []):
        kind, requested = events.pop(0).split()
        sizes.append(int(requested))
        assert kind == "rent" and sizes[-1] == size, out
        while events[0].startswith("read "):
            _, window, result = events.pop(0).split()
            reads.append(int(result))
            assert int(window) == size and 0 <= reads[-1] <= size, out
        if size == 256 and length:
            assert len(reads) == 1 and reads[0] > 0, out
        elif cancel:
            assert events.pop(0) == f"cancel {size}" and 0 not in reads, out
        else:
            assert reads[-1] == 0 and 0 not in reads[:-1], out
        assert events.pop(0) == "return True", out
    assert not events and sum(reads) == length, out
    return sizes, reads, record


def main():
    if not __debug__:
        raise RuntimeError("enable assertions")
    traces, expected, records = [], [], []
    for small in (False, True):
        with TemporaryDirectory() as tmp:
            dll = build(Path(tmp), small)
            for transport in ("watched", "portable"):
                for length in (0, 255, 256, 257, 8193, 16385):
                    sizes, reads, record = check(dll, small, transport, length, False)
                    records.append(record)
                    traces.append(" ".join(map(str, (sizes[0], length, *reads))))
                    expected.append(f"{length} {sum(sizes)}")
                for length in (0, 257):
                    _, _, record = check(dll, small, transport, length, True)
                    records.append(record)
                print("small" if small else "stock", transport, "6 drains and 2 cancelled reads passed", flush=True)
    assert len(records) == 32
    judge(records)
    assert "".join(records) == Path("spec/vigil/traces/drain_window.trace").read_text(), "lease order changed"
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Window.lean"],
                                     input="\n".join(traces) + "\n", text=True, timeout=60)
    assert len(traces) == 24 and output.splitlines() == expected
    print("24 drain traces matched Lean on consumed bytes and requested clear sizes")


if __name__ == "__main__":
    main()
