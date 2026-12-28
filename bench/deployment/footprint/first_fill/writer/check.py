"""Check the combined edit on both exact JIT libraries and separate lease probes."""
from pathlib import Path
import resource
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bench.csharp.idle_buffers.capacity.build import HERE, GROW, SMALL
from bench.deployment.heap.sustained import audit
from .. import check, leases
from .edit import PIN, apply


def boundaries(work, tree):
    # The same consumer sees both DLLs. Omitting GROW must be visible
    # even when the two writes would return the correct response bytes.
    template = (check.ROOT / check.PROGRESS / "Progress.csproj").read_text()
    ref = '<ProjectReference Include="$(Library)" />'
    if template.count(ref) != 1:
        raise ValueError("review Progress reference")
    project = tree / "Boundary.csproj"
    project.write_text(template.replace(ref, '<Reference Include="Http11" HintPath="Http11.dll" />'))
    shutil.copy(HERE / "Boundary.cs.in", tree / "Boundary.cs")
    (tree / "Program.cs").write_text("await Boundary.Check();\n")
    stock = work / "stock/jit/Http11.dll"
    shutil.copy(stock, tree)
    check.build(tree, tree / "bin")
    for arm in ("stock", "inline"):
        shutil.copy(work / arm / "jit/Http11.dll", tree / "bin")
        subprocess.run(["dotnet", tree / "bin/Boundary.dll"], check=True, timeout=30)
        print(arm, "20 response boundaries passed")

    source = tree / "control"
    source.mkdir()
    subprocess.run(["tar", "-xC", source], check=True, input=subprocess.check_output(
        ["git", "archive", PIN, "global.json", "Directory.Build.props", "src/csharp"]))
    apply(source)
    path = source / "src/csharp" / GROW[0]
    path.write_text(path.read_text().replace(GROW[2], GROW[1]))
    check.build(source / "src/csharp/Http11", source / "library")
    shutil.copy(source / "library/Http11.dll", tree / "bin")
    control = subprocess.run(["dotnet", tree / "bin/Boundary.dll"], text=True, timeout=30,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if not control.returncode or "expected 1 writes, got 2" not in control.stdout:
        raise ValueError("missing placement control", control.stdout)
    print("separate writes detected")


def main(work):
    if not __debug__:
        raise ValueError("enable assertions")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory() as folder, patch.object(check, "PIN", PIN), patch.object(check, "edit", apply):
        check.check(work, Path(folder))
    with TemporaryDirectory() as folder:
        boundaries(work, Path(folder))

    # Apply both writer edits after the tracker has replaced pool calls.
    build = audit.build_probe

    def with_writer(tree, templates, changes):
        build(tree, templates, [*changes, SMALL, GROW])

    with TemporaryDirectory() as folder, patch.object(audit, "build_probe", with_writer):
        leases.check(Path(folder))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
