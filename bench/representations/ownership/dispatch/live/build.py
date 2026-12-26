"""Build the live-memory experiment without changing the application or library."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.representations.lifetime.csharp.build import prepare

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[4]


def build(output):
    for name, patch in (("before", None), ("direct", HERE.parents[1] / "direct.patch"),
                        ("reuse", HERE.parent / "reuse.patch")):
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            prepare(ROOT, work, "before")
            if patch:
                subprocess.run(["git", "apply", patch], cwd=work, check=True)
            project = work / "examples/csharp"
            shutil.copyfile(HERE / "Live.cs", project / "Program.cs")
            for source in (HERE / "Peer.cs", HERE / "PoolMeter.cs",
                           ROOT / "tests/library/csharp/TestConnection.cs"):
                shutil.copyfile(source, project / source.name)
            subprocess.run(["dotnet", "build", project, "-c", "Release", "-o", output / name, "-v:q",
                            "-p:UseSharedCompilation=false", "-p:AllowUnsafeBlocks=false"], cwd=work, check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
