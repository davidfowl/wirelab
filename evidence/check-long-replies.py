"""Check that LongReplyChecks, ClientUploadChecks and WaitingClientChecks reject a C# client with one rule broken."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WIRE, BUFFER = "src/csharp/ClientWire.cs", "src/csharp/BodyBuffer.cs"
READER, WRITER, CONNECTION, LATE = "src/csharp/Wire.cs", "src/csharp/ResponseBuffer.cs", "src/csharp/ClientConnection.cs", "src/csharp/LateBuffer.cs"
HELD, DIRTY = "waiting requests hold", "still hold a message"
# What the client does wrong, the change, and what the checks must say.
CHANGES = [
    ("read a long reply to its last byte directly", WIRE,
     "var room = stage.Window(size);\n                int window = DirectWindow((int)payloadLeft, room.Length);",
     "if (payloadLeft == 0) return [];\n                var room = stage.Window(size);\n                int window = (int)Math.Min(payloadLeft, room.Length);", "Left the extra byte unread"),
    ("read past the end directly", WIRE, "Math.Min(left - LastWindowBytes, room)", "room", "Wrong body|Wrong reuse|EndOfStreamException"),
    ("end a long reply at EOF", WIRE, "if (count == 0) throw new EndOfStreamException();", "if (count == 0) return [];", "Accepted a cut reply"),
    ("count a direct read twice", WIRE, "stage.Received(count);\n                    payloadLeft -= count;", "stage.Received(count);\n                    payloadLeft -= Math.Min(payloadLeft, 2 * count);", "Wrong body|Wrong reuse"),
    ("believe the promised length", BUFFER, "if (CanMaterialize(received, declared)) Materialize(declared);\n        else", "if (declared > 0) Materialize(declared);\n        else", "A promise of 16 MiB took"),
    ("wait for a joined write before reading", WIRE, "if (joined) output.Append(request.Body.Span);", "if (joined) { output.Append(request.Body.Span); await transport.WriteAsync(output.Written, token); }", "Wrong pending state|Wrong terminal state"),
    ("send a short body apart from its head", WIRE, "request.Body.Length <= output.Free;", "request.Body.Length < 0;", "Upload changed|Wrong terminal state|Wrong pending state"),
    ("keep the read buffer while the read waits", LATE, "if (!read.IsCompleted) Wait();", "", HELD),
    ("keep the request head", WIRE, "token.ThrowIfCancellationRequested();\n            output.Dispose();", "token.ThrowIfCancellationRequested();", HELD),
    ("keep a head sent with its body", WIRE, "await writer;\n            output.Dispose();", "await writer;", HELD),
    ("return a reply uncleared", READER, "Shared.Return(input, clearArray: true)", "Shared.Return(input)", DIRTY),
    ("return a request uncleared", WRITER, "if (storage != null) ArrayPool<byte>.Shared.Return(storage, clearArray: true)", "if (storage != null) ArrayPool<byte>.Shared.Return(storage)", DIRTY),
    ("leave the old deadline running", CONNECTION, "timeout!.TryReset())", "timeout != null)", "An old deadline ended a new request"),
    ("listen to an old caller", CONNECTION, "using var caller = ", "var caller = ", "An old caller cancelled a new request"),
]


def run(change):
    name, file, old, new, expected = change
    check = "waiting-client" if CHANGES.index(change) > 6 else "client"
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for part in ("global.json", "Directory.Build.props"):
            shutil.copy(ROOT / part, work)
        for part in ("src/csharp", "tests/library/csharp"):
            shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns("bin", "obj"))
        text = (work / file).read_text()
        if text.count(old) != 1:
            raise SystemExit(f"{name}: expected the original text once")
        (work / file).write_text(text.replace(old, new))
        subprocess.run(["dotnet", "build", "-c", "Release", "-v", "q", "--disable-build-servers"],
                       cwd=work / "tests/library/csharp", check=True, stdout=subprocess.DEVNULL)
        try:
            result = subprocess.run(["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", check], cwd=work,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return f"{name}: no answer in 60 s", False
    said = next((line.strip() for line in result.stdout.splitlines() if any(e in line for e in expected.split("|"))), None)
    return f"{name}: {said or next((line for line in result.stdout.splitlines() if 'xception' in line), result.stdout[-200:])}", result.returncode != 0 and said is not None


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(run, CHANGES))
    for text, caught in results:
        print("caught" if caught else "MISSED", text[:200])
    if not all(caught for _, caught in results):
        raise SystemExit(1)
