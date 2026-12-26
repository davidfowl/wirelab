"""Check cancellation at both C# send completions and delete each check in turn."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.body import TASK, VALUE_TASK, Body

OUTPUT = Path("tests/library/csharp/bin/Release/net11.0")
TOKEN = "Wire::System.Threading.CancellationToken <token>P"
CHECK = "System.Threading.CancellationToken::Void ThrowIfCancellationRequested()"
FLUSH = "System.IO.Stream::System.Threading.Tasks.Task FlushAsync(System.Threading.CancellationToken)"


def checkpoints(assembly):
    body = Body(assembly, "PipelineAsync")
    write, = [i for i, r in enumerate(body.rows) if (r["symbol"] or "").startswith(
        "System.IO.Stream::System.Threading.Tasks.ValueTask WriteAsync(")]
    flush = body.only(FLUSH)
    read, = [i for i, r in enumerate(body.rows) if " ReadFinalHeadAsync(" in (r["symbol"] or "")]
    if not write < flush < read:
        raise ValueError("unexpected pipeline operation order")
    check = f"ldarg this\nldflda {TOKEN}\ncall {CHECK}\n"
    following = f"ldarg this\nldfld Wire::System.IO.Stream <transport>P\nldarg this\nldfld {TOKEN}\ncallvirt {FLUSH}"
    for stage, start, task, rest in (("write", write, VALUE_TASK, following), ("flush", flush, TASK, "")):
        try:
            body.match(start, f"callvirt\nawait {task}\n{check}{rest}")
        except ValueError as error:
            raise ValueError(f"missing {stage} checkpoint") from error
    print("Checked Release CIL at write and flush completions.")


def run(work):
    return subprocess.run(["dotnet", work / OUTPUT / "Checks.dll", "--pipeline-write"], input=b"",
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)


def control(work, stage, failure, *, remove_read_guard=False):
    shutil.copy(ROOT / "global.json", work)
    for path in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / path, work / path, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/ClientPipeline.cs"
    code = source.read_text()
    statement = "        token.ThrowIfCancellationRequested();\n"
    call = "        await transport.FlushAsync(token);\n"
    section = statement + call + statement
    if code.count(section) != 1:
        raise ValueError("missing cancellation checks")
    source.write_text(code.replace(section, call + statement if stage == "write" else statement + call))
    if remove_read_guard:
        reader = work / "src/csharp/Wire.cs"
        before = reader.read_text()
        guard = statement + "        pos = 0;\n"
        if before.count(guard) != 1:
            raise ValueError("missing read checkpoint")
        reader.write_text(before.replace(guard, "        pos = 0;\n"))
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "-p:UseSharedCompilation=false"],
                   cwd=work, check=True, timeout=240)
    try:
        checkpoints(work / OUTPUT / "Http11.dll")
    except ValueError as exc:
        if str(exc) != f"missing {stage} checkpoint":
            raise
    else:
        raise RuntimeError("CIL inspection missed a removed check")
    test = run(work)
    if failure is None:
        test.check_returncode()
        print("CIL rejected the missing flush checkpoint. The read guard still stopped the socket call.")
        return
    if not test.returncode or failure not in test.stdout:
        raise RuntimeError(test.stdout[:1000])
    removed = "flush and read guards" if remove_read_guard else "write guard"
    print(f"CIL inspection and the pending I/O probe rejected missing {removed}.")


if __name__ == "__main__":
    checkpoints(ROOT / OUTPUT / "Http11.dll")
    run(ROOT).check_returncode()
    for stage, failure, both in (("write", b"Cancelled pipeline continued or retained the transport", False),
                                 ("flush", None, False), ("flush", b"Read after cancellation", True)):
        with TemporaryDirectory() as directory:
            control(Path(directory), stage, failure, remove_read_guard=both)
