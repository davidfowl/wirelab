"""Check that tests/server/file_replies/checks.py rejects a C# server that sends files badly.

Each change is made in a copy of the library and must fail in the named way."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP, WATCH = "src/csharp/Application.cs", "src/csharp/SocketWatch.cs"
LEFT = "files left open"
# What is broken, what the test must say, the file, its text and the altered text.
CHANGES = [
    ("never close the file", LEFT, "src/csharp/Messages.cs", "if (!leaveOpen) handle.Dispose();", ""),
    ("close a shared file", "HTTP/1.1 500", "src/csharp/Messages.cs", "if (!leaveOpen) handle.Dispose();", "handle.Dispose();"),
    ("lose the file of a late handler", "late handler: 1 " + LEFT, APP, "static done => done.Result.FileContent?.Close()", "static done => { }"),
    ("lose the file when a reply fails", LEFT, APP, "            Settle(HandlerFailure(error));\n", "            Settle(HandlerFailure(error));\n            kept = null;\n"),
    ("promise more than the file has", "AssertionError", APP, "if (RandomAccess.GetLength(content.Handle) < content.Offset + response.ContentLength.GetValueOrDefault())", "if (false)"),
    ("send a file after HEAD", "AssertionError", APP, "if (plan == BodyPlan.Content && response.ContentLength > 0) file = content;", "if (response.ContentLength > 0) file = content;"),
    ("pad a file that shrank", "a second reply followed|the reply looks complete", APP, 'if (count == 0) throw new ApplicationFailure("The file ended before the response");', "if (count == 0) { count = Math.Min(left, block.Length); block.AsSpan(0, count).Clear(); }"),
    ("start at the beginning", "AssertionError", APP, "        long at = file.Offset;", "        long at = 0;"),
    ("copy from the wrong place", "AssertionError", APP, "                at += count;\n", ""),
    ("copy always", "sendfile was not used", APP, "transport is WatchedStream direct && !file.Handle.IsClosed", "transport is WatchedStream direct && file.Handle.IsClosed"),
    ("block while the client is slow", "waited|timed out|TimeoutError", WATCH, "                if (error == Again)\n                {", "                if (error == Again) { Thread.Sleep(1); continue; }\n                if (error == Again)\n                {"),
    ("forget the write deadline", "write deadline: ", APP, "await direct.SendFileAsync(file.Handle, at, left, token);", "await direct.SendFileAsync(file.Handle, at, left, CancellationToken.None);"),
]


def run(change):
    what, sign, name, old, new = change
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as folder:
        # The copy keeps the layout, because the test and its ports are relative to the root.
        copy = Path(folder) / "copy"
        for part in "src/csharp", "tests", "tools":
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__"))
        shutil.copy(ROOT / "global.json", copy)
        if what:
            text = (copy / name).read_text()
            assert text.count(old) == 1, f"{what}: the text to change appears {text.count(old)} times"
            (copy / name).write_text(text.replace(old, new))
        subprocess.run(["dotnet", "build", "tests/server/file_replies/csharp", "-c", "Release", "-p:UseSharedCompilation=false",
                        "-p:TreatWarningsAsErrors=false", "--disable-build-servers", "-v", "quiet"], cwd=copy, check=True, stdout=subprocess.DEVNULL)
        done = subprocess.run([sys.executable, "-B", "tools/netns.py", sys.executable, "-B", "-m", "tests.server.file_replies.checks"],
                              cwd=copy, capture_output=True, text=True, timeout=300)
    output = done.stdout + done.stderr
    if not what:
        assert done.returncode == 0, output
        return "unchanged: passes"
    assert done.returncode, f"{what}: the test passed"
    assert any(one in output for one in sign.split("|")), f"{what}: failed, but not with {sign!r}:\n{output[-1500:]}"
    return f"{what}: rejected"


def report(change):
    try:
        return True, run(change)
    except (AssertionError, subprocess.SubprocessError) as error:
        return False, f"FAILED {error}"


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(report, [(None, None, None, None, None), *CHANGES]))
    print(*(line for _, line in results), sep="\n")
    sys.exit(not all(good for good, _ in results))
