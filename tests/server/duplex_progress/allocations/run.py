"""Count managed bytes per borrowed chunk using one .NET 11 driver across revisions."""
import argparse
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = Path("bin/Release/net11.0")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def prepare(folder, revision, first):
    tree = git("rev-parse", "--verify", "--end-of-options", revision + "^{tree}").decode().strip()
    print(revision, tree, flush=True)
    with tarfile.open(fileobj=BytesIO(git("archive", tree, "global.json", "src/csharp"))) as archive:
        archive.extractall(folder, filter="data")
    library = folder / "src/csharp/Http11"
    (library / "Friend.cs").write_text('[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("Probe")]\n')
    project = library
    if first:
        project = folder / "probe"
        project.mkdir()
        shutil.copy(ROOT / "bench/dotnet/pool-observation/Probe.csproj", project)
        shutil.copy(HERE / "Program.cs.in", project / "Program.cs")
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=project, check=True)
    return library / OUT / "Http11.dll"


def compare(work, revisions):
    libraries = [prepare(work / str(i), rev, i == 0) for i, rev in enumerate(revisions)]
    driver = work / "0/probe" / OUT
    for i in [*range(len(revisions)), *reversed(range(len(revisions)))]:
        shutil.copy(libraries[i], driver)
        print(revisions[i], flush=True)
        subprocess.run(["dotnet", "Probe.dll"], cwd=driver, check=True,
                       env=dict(os.environ, DOTNET_TieredCompilation="0", DOTNET_PROCESSOR_COUNT="2"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="+", help="commit or tree with the matching .NET 11 library API")
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp), parser.parse_args().revision)
