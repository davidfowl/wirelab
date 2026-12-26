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


def build(work):
    for kind, change in CHANGES.items():
        tree = work / kind
        source = tree / "src/csharp"
        shutil.copytree(ROOT / "src/csharp", source, ignore=shutil.ignore_patterns("obj", "bin"))
        shutil.copy(ROOT / "Directory.Build.props", tree)
        if change:
            writer = source / "ResponseBuffer.cs"
            old, new = change
            text = writer.read_text()
            if text.count(old) != 1:
                raise ValueError("review ResponseBuffer before changing it")
            writer.write_text(text.replace(old, new))

        app = tree / "examples/csharp"
        app.mkdir(parents=True)
        project, = (ROOT / "examples/csharp").glob("*.csproj")
        shutil.copy(project, app / "Probe.csproj")
        shutil.copy(HERE / "Program.cs.in", app / "Program.cs")
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                        "-o", str(tree / "publish")], cwd=app, check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
