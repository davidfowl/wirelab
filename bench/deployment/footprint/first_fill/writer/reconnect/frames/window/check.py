"""Use the exact DLLs from the ordinary Native AOT compiler input comparison."""
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from .....check import PARKED, PROGRESS, build, consumer, run
from .edit import PIN

MODES = ("request-line", "chunk-line", "field-names", "read-publication",
         "request-deadline", "body-lifetime", "span-checks", "retirement")


def check(root, tree):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       PROGRESS, PARKED, "tests/library/csharp"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    stock = root / "stock/jit/Http11.dll"
    shutil.copy(stock, tree)
    project = tree / "tests/library/csharp"
    csproj = project / "Checks.csproj"
    text = csproj.read_text()
    old = '<ProjectReference Include="../../../src/csharp/Http11/Http11.csproj" />'
    if text.count(old) != 1:
        raise ValueError("review library reference")
    csproj.write_text(text.replace(old, '<Reference Include="Http11" HintPath="../../../Http11.dll" />'))
    output = tree / "out"
    build(project, output)
    parked, progress = consumer(tree, "Parked"), consumer(tree, "Progress")
    for arm in ("stock", "scratch"):
        dll = root / arm / "jit/Http11.dll"
        shutil.copyfile(dll, output / "Http11.dll")
        for mode in MODES:
            subprocess.run(["dotnet", output / "Checks.dll", mode], cwd=output, check=True, timeout=60)
            print(arm, mode, "passed", flush=True)
        run(parked, dll)
        run(progress, dll)
        run(progress, dll, limited=True)
        print(arm, "parked, concurrent progress and four-slot control passed", flush=True)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
