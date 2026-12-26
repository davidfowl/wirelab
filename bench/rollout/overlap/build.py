"""Build the same host over two pinned public libraries without modifying either."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REVISIONS = {"o": "5797e8e387f135c3e103f3155a1c16bc045fd0dd",
             "n": "51db3972c9a17e1f4db00e79c16c072128b27173"}


def app(work, label):
    return work / label / "bench/rollout/overlap/bin/Release/net11.0/Host.dll"


def hashes(work):
    return {label: [sha256(app(work, label).with_name(file).read_bytes()).hexdigest()
                    for file in ("Host.dll", "Http11.dll")] for label in REVISIONS}


def build(work):
    for label, revision in REVISIONS.items():
        root = work.resolve() / label
        root.mkdir(parents=True)
        sources = subprocess.check_output(
            ["git", "archive", revision, "global.json", "src/csharp"], cwd=ROOT)
        subprocess.run(["tar", "-x"], input=sources, check=True, cwd=root)
        project = root / "bench/rollout/overlap"
        project.mkdir(parents=True)
        for name in ("Host.cs", "Host.csproj"):
            shutil.copy(HERE / name, project)
        subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q",
                        # Archives have their own revision. Do not inherit Git
                        # metadata from a checkout containing the work directory.
                        "-p:EnableSourceControlManagerQueries=false", "-p:EnableSourceLink=false",
                        "-p:UseAppHost=false", f"-p:SourceRevisionId={revision}",
                        f"-p:PathMap={root}=/_/wirelab", f"-p:RestoreSources={root}"],
                       cwd=project, timeout=180, check=True)
    print(hashes(work))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    build(parser.parse_args().work)
