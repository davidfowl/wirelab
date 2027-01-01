"""Check that LongReplyChecks, ClientUploadChecks, WaitingClientChecks and BodyBlocksChecks reject C# code with one rule broken."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WIRE, BUFFER = "src/csharp/ClientWire.cs", "src/csharp/BodyBuffer.cs"
READER, WRITER, CONNECTION, LATE = "src/csharp/Wire.cs", "src/csharp/ResponseBuffer.cs", "src/csharp/ClientConnection.cs", "src/csharp/LateBuffer.cs"
BLOCKS = "src/csharp/BodyBlocks.cs"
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
    ("keep the bytes of an upload", BLOCKS, "block.AsSpan().Clear();", "", "A block still holds an earlier upload"),
    ("start with uncleared memory", BLOCKS, "return new byte[size];", "var fresh = GC.AllocateUninitializedArray<byte>(size);\n        return fresh;", "A block still holds an earlier upload"),
    ("clear a block after giving it away", BLOCKS, "stock.Push(block);", "stock.Push(block);\n                ThreadPool.UnsafeQueueUserWorkItem(static b => b.AsSpan().Clear(), block, false);", "Two uploads hold one block|A block still holds"),
    ("keep every block", BLOCKS, "if (stock.Count == most) continue;\n                stock", "stock", "blocks, at most 4"),
    ("take every block at each visit", BLOCKS, "int n = shelf.Spare[i];", "int n = stock.Count;", "A visit took blocks that every burst needs"),
    ("never take a block back", BLOCKS, "shelf.Spare[i] = stock.Count;", "", "blocks stay after bursts of one"),
    ("stop the visits at once", BLOCKS, "if (empty) timer", "if (empty || rest > TimeSpan.Zero) timer", "Nobody took the idle blocks|The visits stopped while blocks were left"),
    ("never visit", BLOCKS, "timer.Change(rest, rest);", "", "Nobody took the idle blocks"),
    ("end the visits after the look", BLOCKS, ("visiting = false;\n            bool empty", "if (empty) timer"), ("bool empty", "if (empty) visiting = false;\n            if (empty) timer"), "A late block would be kept with nobody to visit"),
    ("forget the other CPUs", BLOCKS, "if (i > 0 && stock.Count == 0) continue;", "if (i > 0) break;", "Another CPU's blocks were not used"),
    ("share a shelf without a lock", BLOCKS, "lock (shelf.Gate)\n            {\n                if (i == 0) shelf.Rented", "{\n                if (i == 0) shelf.Rented", "Two uploads hold one block|A block still holds|xception"),
]


def run(change):
    name, file, old, new, expected = change
    check = "body-blocks" if file == BLOCKS else "waiting-client" if CHANGES.index(change) > 6 else "client"
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        for part in ("global.json", "Directory.Build.props"):
            shutil.copy(ROOT / part, work)
        for part in ("src/csharp", "tests/library/csharp"):
            shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns("bin", "obj"))
        text = (work / file).read_text()
        for before, after in [(old, new)] if isinstance(old, str) else zip(old, new, strict=True):
            if text.count(before) != 1:
                raise SystemExit(f"{name}: expected the original text once")
            text = text.replace(before, after)
        (work / file).write_text(text)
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
