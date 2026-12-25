"""Check that the framing edge test rejects altered C# servers.

Each altered build must fail with the message its change should cause."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import framing_edges
from tests.library.consumers import EXAMPLES

SERVER = "src/csharp/Server.cs"
CHANGES = {
    "ignore spaces inside Content-Length": (SERVER, "Count(item.Trim(' ', '\\t'), 10)",
        "Count(item.Replace(\" \", \"\").Trim(' ', '\\t'), 10)", "space inside Content-Length: status 200"),
    "let a chunk size wrap at 32 bits": (SERVER,
        "if (!Utf8Parser.TryParse(s, out uint n, out int i, 'X') || n > Limit) throw new Rejection(413);",
        "uint n; if (!Utf8Parser.TryParse(s, out ulong wide, out int i, 'X') || (n = (uint)wide) > Limit) throw new Rejection(413);",
        "chunk size that is 5 modulo 2^32: status 200"),
    "skip one empty line before a request": (SERVER, "                var line = await RequestLine(true);\n",
        "                var line = await RequestLine(true);\n                if (line.Length == 0) line = await RequestLine(false);\n",
        "one empty line before the request: status 200"),
    "put a body in an error reply": (SERVER,
        'await Write(Start(ex is Rejection r ? r.Status : 400, true) + "Content-Length: 0\\r\\n\\r\\n");',
        'await Write(Start(ex is Rejection r ? r.Status : 400, true) + "Content-Length: 3\\r\\n\\r\\nbad");',
        "the error reply has a body of 3 bytes"),
}


def run(root):
    done = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                          cwd=root / "examples/csharp", text=True, capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    command, port = EXAMPLES["csharp"]
    moved = [str(root / part) if "/" in part else part for part in command]
    assert Path(moved[-1]).is_file() and moved != command, "the altered build would not be tested"
    EXAMPLES["csharp"] = moved, port
    try:
        framing_edges.check("csharp")
    except (AssertionError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        EXAMPLES["csharp"] = command, port


only = sys.argv[1:]
for change, edit in {"nothing": None, **CHANGES}.items():
    if only and change not in only:
        continue
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "http11"
        for part in ("src/csharp", "examples/csharp"):
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj"))
        for part in ROOT.glob("Directory.*"):
            shutil.copy(part, copy)
        if edit:
            file, old, new, expected = edit
            text = (copy / file).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (copy / file).write_text(text.replace(old, new))
        error = run(copy)
        if not edit:
            assert error is None, error
            continue
        assert error and expected in error, f"{change}: {error}"
        print(f"caught {change}: {error}", flush=True)
