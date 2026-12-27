"""Build the same public server consumer against three isolated source trees."""
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHANGES = {
    "stock": None,
    "compact": ("storage == null ? Limits.LineBytes :", "storage == null ? 256 :"),
    "return": ("if (storage?.Length > Limits.LineBytes) Dispose();\n            else Count = 0;",
               "Dispose();"),
}


def build_probe(tree, templates, changes, *, root=ROOT):
    source = tree / "src/csharp"
    shutil.copytree(root / "src/csharp", source, ignore=shutil.ignore_patterns("obj", "bin"))
    shutil.copy(root / "Directory.Build.props", tree)
    for filename, old, new in changes:
        path = source / filename
        text = path.read_text()
        if text.count(old) != 1:
            raise ValueError(f"review {filename} before changing it")
        path.write_text(text.replace(old, new))

    app = tree / "examples/csharp"
    app.mkdir(parents=True)
    project, = (root / "examples/csharp").glob("*.csproj")
    shutil.copy(project, app / "Probe.csproj")
    for template in templates:
        shutil.copy(template, app / template.stem)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-o", str(tree / "publish")], cwd=app, check=True)


def build(work):
    for kind, change in CHANGES.items():
        edits = [("ResponseBuffer.cs", *change)] if change else []
        build_probe(work / kind, [HERE / "Program.cs.in"], edits)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
