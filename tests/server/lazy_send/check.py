"""Run the stock and candidate watch in isolation. Refuse a duplicated short-send prefix."""
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = "3e615d4928e672c2aed5ab064e3624296250b955"
PATCH = ROOT / "bench/csharp/lazy_send/lazy.patch"
WATCH = Path("src/csharp/SocketWatch.cs")


def build(tree, mode, failure=None):
    project = tree / HERE.relative_to(ROOT)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=120)
    result = subprocess.run(["dotnet", "bin/Release/net11.0/LazySend.dll", mode],
                            cwd=project, capture_output=True, text=True, timeout=45)
    if failure is None:
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        print(mode, result.stdout, sep="\n", end="")
    elif not result.returncode or failure not in result.stderr:
        raise RuntimeError("missed control or wrong failure: " + result.stdout + result.stderr)
    else:
        print("Caught", failure)


def main():
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp)
        for path in [Path("global.json"), Path("Directory.Build.props"), WATCH]:
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_bytes(subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT))
        shutil.copytree(HERE, tree / HERE.relative_to(ROOT), ignore=shutil.ignore_patterns("obj", "bin"))
        build(tree, "eager")
        subprocess.run(["git", "apply", str(PATCH)], cwd=tree, check=True)
        build(tree, "lazy")
        source = (tree / WATCH).read_text()
        advance = "buffer = buffer[sent..];"
        if source.count(advance) != 1:
            raise ValueError("expected one direct-send offset")
        (tree / WATCH).write_text(source.replace(advance, "// Retry the whole buffer."))
        build(tree, "lazy", "InvalidDataException: wrong bytes")


if __name__ == "__main__":
    main()
