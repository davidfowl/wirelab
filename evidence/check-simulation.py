"""Check that the C# simulation rejects altered servers.

Each altered build must fail with the message its change should cause.
.NET timers count whole milliseconds, so a change of one tick alters nothing."""
import argparse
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
    # #101. A body earns one second for every 64 KiB of content received.
    "let any body progress renew the whole deadline": (SERVER, "        long steps = bodyReceived / Limits.BodyRateBytes - before;\n",
        "        long steps = 1; bodyEarned = clock.GetElapsedTime(bodyStart) - TimeSpan.FromSeconds(1);\n", "trickled upload: still open"),
    "never move a body deadline": (SERVER, "        bodyEarned += TimeSpan.FromSeconds(steps);\n", "",
        "upload of 65536 bytes, pieces of 65536: closed early"),
    "move a body deadline by the declared length": (SERVER, "                bodyEarned = TimeSpan.Zero;\n",
        "                bodyEarned = TimeSpan.FromSeconds(Math.Max(0, length) / Limits.BodyRateBytes);\n",
        "upload with a large declared length: still open"),
    "let bytes that arrive at the deadline earn time": (SERVER,
        "        // Bytes that arrive at or after the deadline earn nothing.\n        CheckBodyClock();\n", "",
        "late bytes: a body that arrived at its moved deadline was served"),
    "move the handler deadline with the body": (SERVER,
        "        if (bodyPulled && options.HandlerTimeout < options.BodyTimeout + bodyEarned) phase = ExchangeOutcome.HandlerTimeout;\n", "",
        "streamed upload with a 30 s handler: still open"),
    "let a duplex reply earn more time": (APPLICATION, "        bodyFrozen = true;\n", "",
        "duplex upload with 128 KiB more: still open"),
    "report a byte after the end of an upload": ("src/csharp/HttpRequestBody.cs", "        if (IsComplete) return 0;\n",
        "        if (IsComplete) return 1;\n", "late streamed bytes: the handler read 11 bytes"),
    "never wake a reader that waits for the upload to end": ("src/csharp/HttpRequestBody.cs", "            pending?.TrySetResult();\n", "", "late streamed bytes: no end"),
    "send Early Hints to HTTP/1.0": (APPLICATION, "if (!legacyPeer)", "if (true)",
        "hints for HTTP/1.0"),
    "never send Early Hints": (APPLICATION, "                        SerializeHints(response);\n", "", "hints for HTTP/1.1"),
    "never time a handler": (APPLICATION, "                lifetime.CancelAfter(options.HandlerTimeout);\n                var operation = buffered.Handler(",
        "                var operation = buffered.Handler(", "was cancelled after"),
    "never time a write": ("src/csharp/HttpResponseBody.cs", "        lifetime.CancelAfter(limit);\n", "", "a blocked reply was abandoned after"),
    "answer a request line before its fields arrive": (SERVER, "                var line = await RequestLine(true);\n",
        "                var line = await RequestLine(true);\n                if (line.Span.StartsWith(\"GET /1\"u8)) { await Write(\"HTTP/1.1 200 OK\\r\\nContent-Length: 1\\r\\n\\r\\n1\"); }\n",
        "replies for"),
}


HANDOFF = "src/csharp/ServerHandoff.cs"
EXCHANGES = {
    "unchanged exchanges": None,
    "omit the grant": (SERVER, '                    await Write("HTTP/1.1 100 Continue\\r\\n\\r\\n");\n', "",
        "missing or premature 100"),
    "forget the slot spent on Continue": (APPLICATION,
        "int remaining = options.MaxInterim - (head.Continue ? 1 : 0);", "int remaining = options.MaxInterim;",
        "wrong 103 sequence"),
    "lose the request behind an upload": (SERVER, "if (head.Close) return;", "if (head.Close || head.Continue) return;",
        "lost pipeline successor"),
    "finish duplex with unread input": (APPLICATION,
        '            if (!input.IsComplete) throw new ApplicationFailure("Duplex producer left request content unread");\n',
        "", "duplex terminal before upload completion"),
    "close a successful tunnel": (HANDOFF, "if (handoff.Tunnel) output.Start(200, false);",
        "if (handoff.Tunnel) output.Start(200, true);", "CONNECT switching head"),
    "name a different protocol": (HANDOFF, 'output.Field("Upgrade", request.UpgradeProtocol!, 0);',
        'output.Field("Upgrade", "other", 0);', "Upgrade switching head"),
    "drop read-ahead on switch": (HANDOFF, "input.AsMemory(pos, end - pos)", "ReadOnlyMemory<byte>.Empty",
        "handoff lost bytes"),
}


def moved(changes):
    """Name every edit that no longer matches the source, before building any."""
    return [name for name, edit in changes.items()
            if edit and (ROOT / edit[0]).read_text().count(edit[1]) != 1]


def run(change):
    exchange = change in EXCHANGES
    edit = EXCHANGES[change] if exchange else CHANGES[change]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "http11"
        for part in ("src/csharp", "tests/library/csharp"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj"))
        shutil.copy(ROOT / "global.json", copy)
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, copy)
        if edit:
            file, old, new, _ = edit
            text = (copy / file).read_text()
            (copy / file).write_text(text.replace(old, new))
        build = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                               cwd=copy / "tests/library/csharp", text=True, capture_output=True, timeout=300)
        if build.returncode:
            raise RuntimeError(build.stdout + build.stderr)
        checks = str(copy / "tests/library/csharp/bin/Release/net11.0/Checks.dll")
        suites = [("exchange-schedule", 500)] if exchange else [
            ("simulation", 500), ("schedule", 5000), ("stream-schedule", 5000)]
        reports = []
        for suite, count in suites:
            done = subprocess.run(["dotnet", checks, suite, str(count)], text=True, capture_output=True, timeout=120)
            reports.append(done.stdout)
            if done.returncode:
                break
    if not edit:
        if done.returncode:
            raise AssertionError(done.stderr)
        return "".join(reports).strip()
    if done.returncode != 1 or edit[3] not in done.stderr:
        raise AssertionError(f"{change}: {done.returncode} {done.stderr} {done.stdout}")
    return f"caught {change}: {done.stderr.strip().splitlines()[0][:200]}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exchanges-only", action="store_true", help="limit this run to the exchange schedules")
    args = parser.parse_args()
    changes = EXCHANGES if args.exchanges_only else CHANGES | EXCHANGES
    if stale := moved(changes):
        raise SystemExit("The original text moved: " + ", ".join(stale))
    with ThreadPoolExecutor(2) as pool:
        for line in pool.map(run, changes):
            print(line, flush=True)
