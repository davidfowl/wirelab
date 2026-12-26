"""Exercise chunk size overflow and the span visible to the generator."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .run import HERE, ROOT, change


def check(work, expose):
    shutil.copy(ROOT / "global.json", work)
    lib = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", lib, ignore=shutil.ignore_patterns("bin", "obj"))
    app = lib / "Http11"
    shutil.copy(HERE / "controls/Program.cs.in", app / "Program.cs")
    shutil.copy(HERE / "Rentals.cs.in", app / "Rentals.cs")
    source = lib / "ResponseBuffer.cs"
    reserve = "Reserve(checked(length + (chunked ? 2 : 0)))"
    # Only run the extreme lengths on the checked production expression.
    # The private suffix mutant receives a three-byte payload only.
    if expose:
        change(source, reserve + "[..length]", reserve)
    elif source.read_text().count(reserve + "[..length]") != 1:
        raise ValueError("Expected checked chunk reservation")
    subprocess.run(["dotnet", "build", "-c", "Release", "-v:q", "-p:OutputType=Exe",
                    "-p:ImplicitUsings=enable", f"-p:PathMap={work}=/src"],
                   cwd=app, check=True, timeout=180)
    mode = "expose" if expose else "production"
    result = subprocess.run(["dotnet", "bin/Release/net11.0/Http11.dll", mode], cwd=app,
                            env=dict(os.environ, DOTNET_GCHeapHardLimit="4000000"),
                            capture_output=True, text=True, timeout=30)
    expected = (2, "Generator saw 5 bytes for 3\n") if expose else (0, "")
    if (result.returncode, result.stderr) != expected:
        raise AssertionError(result.stdout + result.stderr)
    print("Caught exposed CRLF" if expose else "Exact three-byte span and both checked overflows passed")


if __name__ == "__main__":
    for expose in (False, True):
        with tempfile.TemporaryDirectory() as folder:
            check(Path(folder), expose)
