"""Check that tests/server/file_replies/checks.py rejects servers that send files badly.

    python3 evidence/check-file-replies.py [csharp|blood|rattle ...]

Each change is made in a copy of the library and must fail in the named way.
Rattle is built with rustc here, so these runs carry no native verdict."""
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
CSHARP = [
    ("never close the file", LEFT, "src/csharp/Messages.cs", "if (!leaveOpen) handle.Dispose();", ""),
    ("close a shared file", "HTTP/1.1 500", "src/csharp/Messages.cs", "if (!leaveOpen) handle.Dispose();", "handle.Dispose();"),
    ("lose the file of a late handler", "late handler: 1 " + LEFT, APP, "static done => done.Result.FileContent?.Close()", "static done => { }"),
    ("lose the file when a reply fails", LEFT, APP, "            Settle(HandlerFailure(error));\n", "            Settle(HandlerFailure(error));\n            kept = null;\n"),
    ("promise more than the file has", "AssertionError", APP, "if (RandomAccess.GetLength(content.Handle) < content.Offset + response.ContentLength.GetValueOrDefault())", "if (false)"),
    ("send a file after HEAD", "AssertionError", APP, "if (plan == BodyPlan.Content && response.ContentLength > 0) file = content;", "if (response.ContentLength > 0) file = content;"),
    ("pad a file that shrank", "a second reply followed|the reply looks complete", APP, 'if (count == 0) throw new ApplicationFailure("The file ended before the response");', "if (count == 0) { count = (int)Math.Min(left, block.Length); block.AsSpan(0, count).Clear(); }"),
    ("start at the beginning", "AssertionError", APP, "        long at = file.Offset;", "        long at = 0;"),
    ("copy from the wrong place", "AssertionError", APP, "                at += count;\n", ""),
    ("copy always", "sendfile was not used", APP, "transport is WatchedStream direct && !file.Handle.IsClosed", "transport is WatchedStream direct && file.Handle.IsClosed"),
    ("block while the client is slow", "waited|timed out|TimeoutError", WATCH, "                if (error == Again)\n                {", "                if (error == Again) { Thread.Sleep(1); continue; }\n                if (error == Again)\n                {"),
    ("forget the write deadline", "write deadline: ", APP, "await direct.SendFileAsync(file.Handle, at, part, token);", "await direct.SendFileAsync(file.Handle, at, part, CancellationToken.None);"),
    ("keep 32 bits of the length", "past_32_bits", "src/csharp/Messages.cs", "generatedLength = length ?? -1;", "generatedLength = length is long n ? (int)n : -1;"),
    ("stop after the first part", "shrinks|past_32_bits", APP, "if (left == 0) return;", "return;"),
    ("send the head alone", "the head left alone", APP, "transport is WatchedStream before", "transport is WatchedStream before && file.Handle.IsClosed"),
]

FILE, SERVE = "src/blood/file.blood", "src/blood/application.blood"
CLOSE = "    if move held is .Some(fd) { std.sys.Fs.close(move fd) ?? () }\n"
BLOOD = [
    # Blood refuses to compile a path that forgets the file, so this one leaks it on purpose.
    ("never close the file", LEFT, FILE, CLOSE, "    if move held is .Some(fd) { let _ = std.os.into_raw(move fd) }\n"),
    ("promise more than the file has", "AssertionError", FILE, "    if left > about.len - want.offset { return .None }\n", ""),
    ("start after the end", "AssertionError", FILE, " || want.offset > about.len { return .None }", " { return .None }"),
    ("send a folder", "AssertionError", FILE, "if !(about.kind is .File) ||", "if"),
    ("fail for a missing file", "AssertionError", FILE, "if !(e.kind is .NotFound) { return .None }", "if true { return .None }"),
    ("keep the fields of a missing file", "AssertionError", FILE, "            res.headers = []\n", ""),
    ("forget the end of the chunk", "AssertionError", FILE, '        tail.push_str("\\r\\n")\n', ""),
    ("pad a file that shrank", "a second reply followed|the reply looks complete", FILE, "return if count == 0 { .None } else { .Some(count) }", "return if count == 0 { .Some(part.left) } else { .Some(count) }"),
    ("start at the beginning", "AssertionError", FILE, ".Some(FilePart { at: want.offset, left })", ".Some(FilePart { at: 0, left })"),
    ("copy from the wrong place", "AssertionError", FILE, "                part.at += n\n", ""),
    ("copy always", "sendfile was not used", FILE, "    if !copies && ", "    if part.at == NEVER && "),
    ("keep 32 bits of the length", "past_32_bits", FILE, ".Some(FilePart { at: want.offset, left })", ".Some(FilePart { at: want.offset, left: left % 4294967296 })"),
    ("send the head alone", "the head left alone", FILE, "    if rest.sent != 0 || start.left == 0 ||", "    if true ||"),
    ("skip a byte after the head", "AssertionError", FILE, "part.at += count - head\n", "part.at += count - head + 1\n"),
    ("count the head as content", "AssertionError|Timeout|timed out", FILE, "part.left -= count - head\n", "part.left -= if count < part.left { count } else { part.left }\n"),
    ("hold the worker while the client is slow", "waited|timed out|TimeoutError", FILE, "                if may_wait(full, rest.size, most) { return .Slow }\n", ""),
]
PART, LIB = "src/rattle/src/file.rs", "src/rattle/src/lib.rs"
RATTLE = [
    ("never close the file", LEFT, PART, "impl FilePart {\n", "impl Drop for FilePart {\n    fn drop(&mut self) { std::mem::forget(self.file.clone()); }\n}\n\nimpl FilePart {\n"),
    ("promise more than the file has", "AssertionError", PART, "map_or(true, |end| end > size)", "map_or(true, |_| size == u64::MAX)"),
    ("send a folder", "AssertionError", PART, "if !about.is_file() {", "if false {"),
    ("send a file after HEAD", "AssertionError", PART, "if !envelope.send_body { self.left = 0; }", ""),
    ("forget the end of the chunk", "AssertionError", PART, '            end.splice(..0, *b"\\r\\n");\n', ""),
    ("pad a file that shrank", "a second reply followed|the reply looks complete", PART, "            Ok(0) => {\n                self.broken = true;\n                return Err(io::ErrorKind::UnexpectedEof.into());\n            }\n            other", "            Ok(0) => self.left,\n            other"),
    ("start at the beginning", "AssertionError", PART, "Self { file, at, left,", "Self { file, at: 0, left,"),
    ("send from the same place", "AssertionError", PART, "        self.at += sent as u64;\n", ""),
    ("keep 32 bits of the length", "past_32_bits", PART, "Self { file, at, left,", "Self { file, at, left: left as u32 as usize,"),
    ("copy always", "sendfile was not used", PART, "Some(socket) if !self.copies =>", "Some(socket) if socket < 0 =>"),
    ("hold the worker while the client is slow", "waited|timed out|TimeoutError", LIB, "let unsent = if from_file { reply.file_waits() }", "let unsent = if from_file { false }"),
    ("send the head alone", "the head left alone", PART, "const MORE_FOLLOWS: u32 = 0x4000 | 0x8000;", "const MORE_FOLLOWS: u32 = 0x4000;"),
]
RUSTC = ["rustc", "--edition=2024", "--cap-lints", "allow", "-O"]
# The name for the test, what to copy, how to build it and what to break.
SERVERS = {
    "csharp": ("C#", ["src/csharp"], [(["dotnet", "build", "tests/server/file_replies/csharp", "-c", "Release", "-p:UseSharedCompilation=false",
                                      "-p:TreatWarningsAsErrors=false", "--disable-build-servers", "-v", "quiet"], ".")], CSHARP),
    "blood": ("Blood", ["src/blood"], [(["blood", "build", "-o", "files"], "tests/server/file_replies/blood")], BLOOD),
    "rattle": ("Rattle", ["src/rattle/src", "src/rattle/checks"], [
        (["mkdir", "bazel-bin"], "src/rattle"),
        ([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "bazel-bin/libhttp11.rlib"], "src/rattle"),
        ([*RUSTC, "--extern", "http11=bazel-bin/libhttp11.rlib", "checks/files.rs", "-o", "bazel-bin/files"], "src/rattle")], RATTLE),
}


def run(job):
    language, (what, sign, name, old, new) = job
    server, folders, steps, _ = SERVERS[language]
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as folder:
        # The copy keeps the layout, because the test and its ports are relative to the root.
        copy = Path(folder) / "copy"
        for part in *folders, "tests", "tools":
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", "__pycache__", ".blood"))
        shutil.copy(ROOT / "global.json", copy)
        (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/server/file_replies/blood"] }\n')
        if what:
            text = (copy / name).read_text()
            assert text.count(old) == 1, f"{what}: the text to change appears {text.count(old)} times"
            (copy / name).write_text(text.replace(old, new))
        for command, where in steps:
            built = subprocess.run(command, cwd=copy / where, capture_output=True, text=True)
            assert built.returncode == 0, f"{language}, {what}: {command[0]} failed\n{(built.stdout + built.stderr)[-1500:]}"
        done = subprocess.run([sys.executable, "-B", "tools/netns.py", sys.executable, "-B", "-m", "tests.server.file_replies.checks", server],
                              cwd=copy, capture_output=True, text=True, timeout=300)
    output = done.stdout + done.stderr
    if not what:
        assert done.returncode == 0, output
        return f"{server}, unchanged: passes"
    assert done.returncode, f"{server}, {what}: the test passed"
    assert any(one in output for one in sign.split("|")), f"{server}, {what}: failed, but not with {sign!r}:\n{output[-1500:]}"
    return f"{server}, {what}: rejected"


def report(job):
    try:
        return True, run(job)
    except (AssertionError, subprocess.SubprocessError) as error:
        return False, f"FAILED {error}"


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        jobs = [(name, change) for name in sys.argv[1:] or SERVERS for change in [(None,) * 5, *SERVERS[name][3]]]
        results = list(pool.map(report, jobs))
    print(*(line for _, line in results), sep="\n")
    sys.exit(not all(good for good, _ in results))
