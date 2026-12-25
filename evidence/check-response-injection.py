"""Check that the response injection test rejects a C#, Blood and Rattle library with a check removed.

Each altered build must put the forbidden byte on the wire and fail the test.
Rattle is built with rustc here, so its runs carry no native verdict."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.library import response_injection
from tests.library.handlers import APPS

RUSTC = ["rustc", "--edition=2024", "-A", "dead_code", "-O"]
BUILDS = {
    "csharp": (["src/csharp", "tests/library/csharp"],
               [(["dotnet", "build", "-c", "Release", "--disable-build-servers"], "tests/library/csharp")],
               ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll"]),
    "blood": (["src/blood", "tests/library/blood"],
              [(["blood", "build", "-o", "checks"], "tests/library/blood")],
              ["tests/library/blood/checks"]),
    "rattle": (["src/rattle/src", "src/rattle/checks"],
               [([*RUSTC, "--crate-type", "rlib", "--crate-name", "http11", "src/lib.rs", "-o", "libhttp11.rlib"], "src/rattle"),
                ([*RUSTC, "--extern", "http11=libhttp11.rlib", "checks/handler.rs", "-o", "handler"], "src/rattle")],
               ["src/rattle/handler"]),
}
CHANGES = {
    "csharp": [("write a field without checking it", "src/csharp/ResponseBuffer.cs", "            ValidateField(name, value);\n", "")],
    "blood": [("accept any byte in a field value", "src/blood/application.blood",
               "        for b in value { if b != 9 && (b < 32 || b > 126) { return false } }\n        tx.push_bytes(name)\n",
               "        tx.push_bytes(name)\n")],
    "rattle": [("accept any byte in a field name", "src/rattle/src/lib.rs", "            || !name.bytes().all(message::token)\n", ""),
               ("accept any byte in a field value", "src/rattle/src/lib.rs",
                "            || !value.iter().all(|&c| c == 9 || (32..=126).contains(&c)) {", "            {")],
}


def run(root, name):
    parts, steps, command = BUILDS[name]
    for step, folder in steps:
        done = subprocess.run(step, cwd=root / folder, text=True, capture_output=True, timeout=300)
        if done.returncode:
            raise RuntimeError(done.stdout[-2000:] + done.stderr[-2000:])
    original = APPS[name]
    moved = [str(root / part) if "/" in part else part for part in command]
    assert Path(moved[-1]).is_file(), "the altered build would not be tested"
    APPS[name] = moved, original[1]
    try:
        response_injection.check(name)
    except (AssertionError, OSError) as error:
        return str(error) or type(error).__name__
    finally:
        APPS[name] = original


for name in sys.argv[1:] or CHANGES:
    for change, file, old, new in [("nothing", None, None, None), *CHANGES[name]]:
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "http11"
            for part in BUILDS[name][0]:
                shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("bin", "obj", ".blood"))
            for part in ROOT.glob("Directory.*"):
                shutil.copy(part, copy)
            if name == "blood":
                (copy / "workspace.blood").write_text('Workspace { members: ["src/blood", "tests/library/blood"] }\n')
            if file:
                text = (copy / file).read_text()
                assert text.count(old) == 1, f"{name}, {change}: the original text moved"
                (copy / file).write_text(text.replace(old, new))
            error = run(copy, name)
            if not file:
                assert error is None, f"{name}: {error}"
                continue
            assert error and ("responses" in error or "reached the wire" in error or "HTTP/1.1 200" in error), f"{name}, {change}: {error}"
            print(f"{name}: caught {change}: {error[:150]}", flush=True)
