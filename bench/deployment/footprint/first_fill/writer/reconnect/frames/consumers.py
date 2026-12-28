"""Replay deterministic deadline schedules and concurrent slot handover on all four DLLs."""
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from ....check import PARKED, PROGRESS, build, consumer, run
from .edit import PIN, ARMS


def check(root, tree):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       PROGRESS, PARKED, "tests/library/csharp"])
    subprocess.run(["tar", "-xC", tree], input=archive, check=True)
    shutil.copy(root / "stock/host/Http11.dll", tree)
    parked, progress = consumer(tree, "Parked"), consumer(tree, "Progress")
    checks = Path(__file__).resolve().parent.parent / "idle/checks"
    project = tree / checks.relative_to(Path.cwd())
    project.mkdir(parents=True)
    shutil.copy(checks / "Program.cs", project)
    template = (checks / "Checks.csproj").read_text()
    reference = '<ProjectReference Include="../../../../../../../../src/csharp/Http11/Http11.csproj" />'
    if template.count(reference) != 1:
        raise ValueError("review EOF reference")
    (project / "Checks.csproj").write_text(template.replace(reference,
        '<Reference Include="Http11" HintPath="../../../../../../../../Http11.dll" />'))
    build(project, project / "bin")
    for arm in (*ARMS, "scratch"):
        library = root / arm / "host/Http11.dll"
        shutil.copyfile(library, project / "bin/Http11.dll")
        subprocess.run(["dotnet", project / "bin/Checks.dll"], check=True, timeout=30)
        run(parked, library)
        run(progress, library)
        run(progress, library, limited=True)
        print(arm, "parked reads, concurrent progress and four-slot control passed")


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
