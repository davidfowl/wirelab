"""Build the four .NET async combinations in new disposable directories."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
# The last revision with generated state machines. All four builds start there.
BASE = "5d74852f"
ARMS = ("ordinary", "unpooled", "hybrid", "runtime")
APPS = ("examples/csharp", "tests/library/csharp", "comparison/boundary/csharp")
LIBRARY = Path("src/csharp/Http11")
OUTPUT = Path("bin/Release/net11.0/Http11.dll")
BUILDER = re.compile(r"^    \[AsyncMethodBuilder\(typeof\(PoolingAsyncValueTaskMethodBuilder(?:<>)?\)\)\]\n", re.M)


def prepare(work, arm):
    tree = work / arm
    tree.mkdir()
    archive = subprocess.run(["git", "archive", BASE, "global.json", "src/csharp", *APPS, "conformance"],
                             cwd=ROOT, stdout=subprocess.PIPE, check=True, timeout=60)
    subprocess.run(["tar", "-x", "-C", tree], input=archive.stdout, check=True, timeout=60)
    if arm in ("unpooled", "runtime"):
        removed = 0
        for path in (tree / "src/csharp").glob("*.cs"):
            source, count = BUILDER.subn("", path.read_text())
            if count:
                path.write_text(source)
                removed += count
        if removed != 10:
            raise ValueError(f"expected ten pooled methods, found {removed}")
    if arm in ("hybrid", "runtime"):
        for project in (tree / LIBRARY / "Http11.csproj", tree / "src/csharp/Direct.csproj"):
            text = project.read_text()
            if "<Features>" in text or text.count("<TargetFramework>net11.0") != 1:
                raise ValueError("unexpected compiler settings")
            project.write_text(text.replace("<TargetFramework>", "<Features>runtime-async=on</Features>\n    <TargetFramework>"))


def build(tree):
    with (tree / "build.log").open("w") as log:
        for path in (*APPS, "src/csharp"):
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                           cwd=tree / path, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
    hashes = {sha256((tree / path / OUTPUT).read_bytes()).hexdigest() for path in (*APPS, LIBRARY)}
    if len(hashes) != 1:
        raise ValueError("different libraries in the same trial")
    return tree.name, hashes.pop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    for arm in ARMS:
        prepare(work, arm)
    with ThreadPoolExecutor(max_workers=2) as pool:
        print(json.dumps(dict(pool.map(build, [work / arm for arm in ARMS]))))
