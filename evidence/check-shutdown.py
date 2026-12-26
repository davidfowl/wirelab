"""Challenge admission, competing deadlines and writer progress in temporary C# builds."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "conformance"))
from shutdown import LENGTH, schedule

def build(work):
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "-p:UseSharedCompilation=false"], cwd=work,
                   check=True, timeout=180)
    return ["dotnet", str(work / "tests/library/csharp/bin/Release/net11.0/Checks.dll"), "--shutdown"]


with tempfile.TemporaryDirectory() as tmp:
    work = Path(tmp)
    shutil.copy(root / "global.json", work)
    for name in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(root / name, work / name, ignore=shutil.ignore_patterns("obj", "bin"))
    source = work / "src/csharp/Server.cs"
    original = text = source.read_text()
    admission = """if (draining.IsCancellationRequested)
                {
                    Settle(ExchangeOutcome.Cancelled);
                    return;
                }"""
    # Stopping also cancels the wait for a pending head. The sample taken
    # before dispatch sees that, and refuses the successor on its own.
    sample = """                token.ThrowIfCancellationRequested();
                CheckBodyClock();
"""
    for guard in ("!draining.IsCancellationRequested && ", admission, sample):
        if text.count(guard) != 1:
            raise ValueError(f"expected one gate matching {guard!r}")
        text = text.replace(guard, "")
    source.write_text(text)
    command = build(work)
    try:
        schedule(command, "stream", False)
    except ValueError as error:
        if str(error) != "host control expected b'stopped Drained 0', got b'stopped Drained 1'":
            raise
        print("The response and EOF passed. The host counter caught one late handler call.")
    else:
        raise RuntimeError("Missing witness. Check whether the successor was buffered before stop.")

    # Stop must not buy the application a fresh request body budget.
    enter = "                if (!await app.RespondAsync(this, head, headers, stage, trailers, timeout)) return;"
    if original.count(enter) != 1:
        raise ValueError("unexpected streaming dispatch")
    source.write_text(original.replace(enter, """                using var renew = handling == BodyHandling.Pull
                    ? draining.Register(() => timeout.CancelAfter(options.BodyTimeout)) : default;
""" + enter))
    command = build(work)
    for phase in ("read", "trailers"):
        schedule(command, phase, False)
        schedule(command, phase, True)
        try:
            schedule(command, phase, False, deadline=True)
        except TimeoutError as error:
            if not str(error).startswith("body deadline extended"):
                raise
            print(phase, "passed completion and grace expiry.", error)
        else:
            raise RuntimeError("Restarting the body deadline passed")

    # Restore the gate. Leave one byte per socket visible so all three
    # operations have started, then serialize the rest behind a shared lock.
    source.write_text(original)
    writer = work / "src/csharp/HttpResponseBody.cs"
    text = writer.read_text()
    lock = "    readonly Lock gate = new();"
    send = "                    await WriteSegmentAsync(destination, buffer.Written, link);"
    if text.count(lock) != 1 or text.count(send) != 2:
        raise ValueError("unexpected response writer")
    text = text.replace(lock, lock + "\n    static readonly SemaphoreSlim shared = new(1);")
    writer.write_text(text.replace(send, """                    await WriteSegmentAsync(destination, buffer.Written[..1], link);
                    await shared.WaitAsync(deadline.Token);
                    try { await WriteSegmentAsync(destination, buffer.Written[1..], link); }
                    finally { shared.Release(); }""", 1))
    command = build(work)
    schedule(command, "write", False)
    schedule(command, "writers", True, resume=[])
    try:
        schedule(command, "mixed", True, resume=[2, 3])
    except ValueError as error:
        if str(error) != f"graceful write length expected {LENGTH}, got 1":
            raise
        print("A shared writer lock passed single drain and all-expire. Reader 2 received only one byte.")
    else:
        raise RuntimeError("Serialized output passed the mixed writer schedule")
