"""Check that the differential fuzzer catches altered C# parsers within its budget.

Each change loosens one parsing rule in a copy of the C# library. The fuzzer
then runs with the same seed and budget as in verify.sh, and must report a
difference from Blood and Rattle. The unchanged copy must report none."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.fuzz import differential

SEED, CASES = 1, 4000
SERVER, WIRE, CHAIN = (f"src/csharp/{name}.cs" for name in ("Server", "Wire", "TransferChain"))
CHANGES = {
    "accept a bare LF as a line end": (WIRE, "switch (LineTable.Step(b, afterCR))", "switch (b == 10 ? 3 : LineTable.Step(b, afterCR))"),
    "skip any two bytes after chunk data": (SERVER, "if (afterChunk) await ReadLineBytes(0);",
        "if (afterChunk) for (int skip = 0; skip < 2; skip++) { if (pos == end) await Fill(); pos++; }"),
    "ignore the codings after chunked": (CHAIN, "state=CodingTable.Step(state,chunk?1:0);", "if (state!=2) state=CodingTable.Step(state,chunk?1:0);"),
    "accept a field line that starts with a space": (SERVER, "        int k = s.IndexOf((byte)':');\n",
        "        s = s.TrimStart(\" \\t\"u8); int k = s.IndexOf((byte)':');\n"),
    "accept an empty Transfer-Encoding element": (SERVER,
        "                                if (element.AsSpan().Trim(\" \\t\").IsEmpty) throw new InvalidDataException();\n",
        "                                if (element.Length > 99) throw new InvalidDataException();\n"),
    "accept a repeated Content-Length": (SERVER, "                            length = Count(value);", "                            length = Count(value.Split(',')[0]);"),
    "finish a body at the last chunk size": (SERVER, "payloadEnd = await ReadTrailers();", "payloadEnd = [];"),
}


def run(root):
    done = subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers"],
                          cwd=root / "examples/csharp", text=True, capture_output=True, timeout=300)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    command = differential.COMMANDS["csharp"]
    moved = [str(root / part) if "/" in part else part for part in command]
    assert Path(moved[-1]).is_file() and moved != command, "the altered build would not be tested"
    differential.COMMANDS["csharp"] = moved
    try:
        return differential.run(list(differential.COMMANDS), SEED, CASES)[0]
    finally:
        differential.COMMANDS["csharp"] = command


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
            file, old, new = edit
            text = (copy / file).read_text()
            assert text.count(old) == 1, f"{change}: the original text moved"
            (copy / file).write_text(text.replace(old, new))
        failures = run(copy)
        if not edit:
            assert not failures, "\n".join(failures)
            print(f"the unchanged copy: no difference in {CASES} inputs", flush=True)
            continue
        assert failures, f"{change}: the fuzzer found nothing in {CASES} inputs"
        print(f"caught {change}: {failures[0].splitlines()[0][:170]}", flush=True)
