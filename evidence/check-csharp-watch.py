"""Check that the socket watch test rejects altered C# listeners (#295).

Each altered build must fail in the named step of tests/library/csharp/WatchChecks.cs."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WATCH = "src/csharp/SocketWatch.cs"
LOOK = "while (Interlocked.CompareExchange(ref state, Waiting, Idle) != Idle)"
CHANGES = {
    "give everything to the pool": ("bool pool = start <", "bool pool = true || start <", "one thread waits and serves"),
    "forget a report nobody waits for": ("Interlocked.Exchange(ref state, Ready) == Waiting;", "Interlocked.CompareExchange(ref state, Ready, Waiting) == Waiting;",
        "a report before the reader waits"),
    # The moment between the last look and the wait is too short to hit, so
    # both of these make it longer. The first one must still pass.
    "wait slowly": (LOOK, "Thread.SpinWait(5000);\n            " + LOOK, None),
    "wait slowly without looking for a report": (LOOK, "Thread.SpinWait(5000);\n            while (Interlocked.Exchange(ref state, Waiting) == Waiting)",
        "a report before the reader waits"),
    "forget the bytes behind an empty read": ("(count, error, more) = (0, null, true);", "(count, error, more) = (0, null, false);", "one thread waits and serves"),
    "take a full read to be the last": ("more = count == destination.Length;", "more = count == 0;", "input beyond one read"),
    "forget that the client ended": ("stream.PeerEnded = true;", "{ }", "a client that ends its side at once"),
    "never ask when a write can go on": ("if (Stream.watch.WatchWrites(Stream)) return false;\n                    status", "return false;\n                    status", "a reply larger than the socket takes"),
    "drop the second part of a write": ("rest = rest[(sent - first)..];", "rest = default;", "a reply larger than the socket takes"),
    "keep the batch from the second thread": ("while (current.Take() is { } side) ThreadPool.UnsafeQueueUserWorkItem(side, preferLocal: false);", "",
        "requests found together"),
    "leave the watch with a blocked handler": ("if ((seen & 1) != 0 && Interlocked", "if (false && Interlocked", "many blocked handlers"),
    "lose a thread to every blocked handler": (" || Volatile.Read(ref away) >= Environment.ProcessorCount", "",
        "many blocked handlers"),
    "ignore a cancelled wait": ("static side => ((Side)side!).Cancel()", "static side => { }", "stop"),
}


def run(change, source=WATCH):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        skip = shutil.ignore_patterns("bin", "obj")
        for part in ("src/csharp", "tests/library/csharp", "tests/server/simulation"):
            shutil.copytree(ROOT / part, root / part, ignore=skip)
        for name in ("Directory.Build.props", "global.json"):
            shutil.copy(ROOT / name, root)
        if change:
            old, new, _ = change
            text = (root / source).read_text()
            assert text.count(old) == 1, f"the original text moved: {old}"
            (root / source).write_text(text.replace(old, new))
        build = subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release", "--disable-build-servers", "-p:TreatWarningsAsErrors=false"],
                               cwd=root, capture_output=True, text=True, timeout=300)
        assert build.returncode == 0, build.stdout[-2000:]
        done = subprocess.run(["dotnet", str(root / "tests/library/csharp/bin/Release/net11.0/Checks.dll"), "watch"],
                              env=dict(os.environ, DOTNET_DbgEnableMiniDump="0"), capture_output=True, text=True, timeout=200)
        return None if done.returncode == 0 else next(line for line in done.stderr.splitlines() if "Unhandled exception" in line)


error = run(None)
assert error is None, error
# A broken observer used to count as catching an unlimited worker pool.
# Simulate missing names independently of the runtime's naming behavior.
predicate = '== "HTTP watch") count++;'
missing = run((predicate, predicate.replace("HTTP watch", "unrelated"), None),
              "tests/library/csharp/WatchChecks.cs")
assert missing and "too few visible watcher threads (0)" in missing, missing
print("caught missing native names", flush=True)
for title, change in CHANGES.items():
    if change[-1] is None:
        error = run(change)
        assert error is None, f"{title}: {error}"
        print(f"passed {title}", flush=True)
        continue
    # Thread timing decides some of these, so one run can miss the fault.
    for attempt in range(5):
        error = run(change)
        if error:
            break
    assert error and f"InvalidDataException: {change[-1]}: " in error, f"missed: {title}: {error}"
    if title == "leave the watch with a blocked handler":
        assert "OperationCanceledException" in error or "TimeoutException" in error, error
    if title == "lose a thread to every blocked handler":
        assert "too many watcher threads" in error, error
    print(f"caught {title}: {error.split(': ', 2)[2][:120]}", flush=True)
