"""Check that the C# simulation rejects altered servers.

Each altered build must fail with the message its change should cause.
.NET timers count whole milliseconds, so a change of one tick alters nothing."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SERVER, APPLICATION = "src/csharp/Server.cs", "src/csharp/Application.cs"
CHANGES = {
    "nothing": None,
    "head deadline one millisecond late": (SERVER, "timeout.CancelAfter(options.HeaderTimeout);",
        "timeout.CancelAfter(options.HeaderTimeout + TimeSpan.FromMilliseconds(1));", "head cut at 0: still open"),
    "head deadline one millisecond early": (SERVER, "timeout.CancelAfter(options.HeaderTimeout);",
        "timeout.CancelAfter(options.HeaderTimeout - TimeSpan.FromMilliseconds(1));", "head cut at 0: closed early"),
    "body deadline doubled": (SERVER, "timeout.CancelAfter(BodyLimit);", "timeout.CancelAfter(BodyLimit * 2);", "body cut at"),
    "time the connection by the system clock": (APPLICATION,
        "using var lifetime = new CancellationTokenSource(Timeout.InfiniteTimeSpan, settings.TimeProvider);",
        "using var lifetime = new CancellationTokenSource();", "still open"),
    "time a head only from its first byte": (SERVER, "                timeout.CancelAfter(options.HeaderTimeout);\n                var line = await RequestLine(true);\n",
        "                await Fill();\n                timeout.CancelAfter(options.HeaderTimeout);\n                var line = await RequestLine(false);\n",
        "still open"),
    "serve a body that arrives at its deadline": (SERVER, "static bool WithinBodyBudget(long elapsed, long limit) => elapsed < limit;",
        "static bool WithinBodyBudget(long elapsed, long limit) => elapsed <= limit;", "a body that arrived at its deadline was served"),
    "report a byte after the end of an upload": ("src/csharp/HttpRequestBody.cs", "        if (IsComplete) return 0;\n",
        "        if (IsComplete) return 1;\n", "read the wrong bytes"),
    "never wake a reader that waits for the upload to end": ("src/csharp/HttpRequestBody.cs", "            pending?.TrySetResult();\n", "", "still open eight minutes"),
    "send Early Hints to HTTP/1.0": (APPLICATION, "            while (legacyPeer && response.AfterHints != null) response = await response.AfterHints(token);\n", "",
        "hints for HTTP/1.0"),
    "never send Early Hints": (APPLICATION, "                    SerializeHints(response);\n", "", "hints for HTTP/1.1"),
    "never time a handler": (APPLICATION, "                lifetime.CancelAfter(options.HandlerTimeout);\n", "", "was cancelled after"),
    "never time a write": ("src/csharp/HttpResponseBody.cs", "        lifetime.CancelAfter(limit);\n", "", "a blocked reply was abandoned after"),
    "answer a request line before its fields arrive": (SERVER, "                var line = await RequestLine(true);\n",
        "                var line = await RequestLine(true);\n                if (line.Span.StartsWith(\"GET /1\"u8)) { await Write(\"HTTP/1.1 200 OK\\r\\nContent-Length: 1\\r\\n\\r\\n1\"); }\n",
        "replies for"),
}


def run(change):
    edit = CHANGES[change]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "http11"
        for part in ("src/csharp", "tests/library/csharp"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj"))
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, copy)
        if edit:
            file, old, new, _ = edit
            text = (copy / file).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (copy / file).write_text(text.replace(old, new))
        build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                               cwd=copy / "tests/library/csharp", text=True, capture_output=True, timeout=300)
        if build.returncode:
            raise RuntimeError(build.stdout + build.stderr)
        checks = str(copy / "tests/library/csharp/bin/Release/net11.0/Checks.dll")
        done = subprocess.run(["dotnet", checks, "simulation", "500"], text=True, capture_output=True, timeout=120)
        if done.returncode == 0:
            first = done.stdout
            done = subprocess.run(["dotnet", checks, "schedule", "5000"], text=True, capture_output=True, timeout=120)
            done.stdout = first + done.stdout
        if done.returncode == 0:
            first = done.stdout
            done = subprocess.run(["dotnet", checks, "stream-schedule", "5000"], text=True, capture_output=True, timeout=120)
            done.stdout = first + done.stdout
    if not edit:
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()
    assert done.returncode == 1 and edit[3] in done.stderr, f"{change}: {done.returncode} {done.stderr} {done.stdout}"
    return f"caught {change}: {done.stderr.strip().splitlines()[0][:200]}"


with ThreadPoolExecutor(2) as pool:
    for line in pool.map(run, CHANGES):
        print(line, flush=True)
