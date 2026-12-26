"""Check the compiled server split and distinguish a hidden change from a visible one."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.body import Body
from verification.request_line import read, translate, check_caller

CHECKS = Path("tests/library/csharp")
BIN = Path("bin/Release/net11.0")
TEST = CHECKS / BIN / "Checks.dll"


def lean(work, module, reject=False):
    proc = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"],
                          cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                          text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        if proc.returncode != 1 or not any("'RequestLineIL.operands'" in line and "sorryAx" in line
                                           for line in proc.stdout.splitlines()):
            raise RuntimeError(proc.stdout[:1200])
        return
    if proc.returncode or "sorryAx" in proc.stdout:
        raise RuntimeError(proc.stdout[:1200])
    print(proc.stdout, end="")


def verify(work, dll, expected=None):
    values = translate(read(dll, "RequestSeparators"))
    check_caller(read(dll, "ParseRequestLine"), Body(dll))
    if expected is not None and values != expected:
        raise ValueError(values)
    print(dll.name, "search bytes and suffix guard", values)
    definitions = [f"def {key} : UInt8 := {value}"
                   for key, value in zip(("first", "second", "extra"), values, strict=True)]
    (work / "RequestLineBytes.lean").write_text("\n".join(
        ["namespace RequestLineBytes", *definitions, "end RequestLineBytes", ""]))
    lean(work, "RequestLineBytes")
    lean(work, "RequestLineIL", reject=expected is not None)


def check(work):
    for module in ("RequestLineSplit", "RequestLineIL"):
        shutil.copy(ROOT / "lean" / (module + ".lean"), work)
    lean(work, "RequestLineSplit")
    verify(work, ROOT / "src/csharp" / BIN / "Direct.dll")
    library = CHECKS / BIN / "Http11.dll"
    verify(work, ROOT / library)
    subprocess.run(["dotnet", ROOT / TEST, "request-line"], check=True, timeout=30)

    shutil.copy(ROOT / "global.json", work)
    for folder in (Path("src/csharp"), CHECKS):
        shutil.copytree(ROOT / folder, work / folder, ignore=shutil.ignore_patterns("bin", "obj"))
    path = work / "src/csharp/Server.cs"
    source = path.read_text()
    for site, expected, visible in (
        ("version.Contains", [32, 32, 9], False),
        ("rest.IndexOf", [32, 9, 32], True),
    ):
        before = site + "((byte)' ')"
        if source.count(before) != 1:
            raise ValueError(site)
        path.write_text(source.replace(before, site + r"((byte)'\t')"))
        subprocess.run(["dotnet", "build", CHECKS, "-c", "Release"], cwd=work, check=True, timeout=180)
        verify(work, work / library, expected)
        probe = subprocess.run(["dotnet", work / TEST, "request-line"], cwd=work,
                               capture_output=True, text=True, timeout=30)
        if visible:
            if probe.returncode == 0 or "Unexpected dispatch or reply count" not in probe.stderr:
                raise RuntimeError(probe.stdout + probe.stderr)
            print("Both Lean and the public handler test rejected the changed second delimiter.")
        else:
            probe.check_returncode()
            print("Lean rejected the changed suffix guard. Version validation masked it on the wire.")

    # The splitter does not know which line it receives. Check the compiled
    # caller independently by reversing the one-empty-line decision.
    skip = "if (line.IsEmpty) line = await RequestLine(true);"
    if source.count(skip) != 1:
        raise ValueError("Missing empty line check")
    path.write_text(source.replace(skip, skip.replace("line.IsEmpty", "!line.IsEmpty")))
    subprocess.run(["dotnet", "build", CHECKS, "-c", "Release"], cwd=work, check=True, timeout=180)
    try:
        check_caller(read(work / library, "ParseRequestLine"), Body(work / library))
    except ValueError as error:
        if not str(error).startswith("Unrecognized request-line instructions"):
            raise
        print("The caller check rejected the reversed empty-line branch.")
    else:
        raise RuntimeError("Reversed empty-line branch accepted")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp))
