"""Change only the first side eligible for early sharing. Preserve the time test."""
import argparse
from pathlib import Path
import shutil
import subprocess

from .build import PIN, ROOT, change, compile_project, digest, instrument


def second(src):
    return change(src, "(share || Stopwatch.GetTimestamp() - start > BatchTicks)",
                  "((share && served >= 2) || Stopwatch.GetTimestamp() - start > BatchTicks)")


def copy_host(old, new):
    for name in ("Store.dll", "Store.deps.json", "Store.runtimeconfig.json"):
        shutil.copy(old / name, new)


def probe(root):
    lib = root.with_name(root.name + ".tree") / "src/csharp"
    path = lib / "SocketWatch.cs"
    before = path.read_text()
    target = root.with_name(root.name + ".two")
    target.mkdir()
    try:
        path.write_text(second(before))
        print(path.name, digest(path), flush=True)
        compile_project(lib / "Http11", target)
    finally:
        path.write_text(before)
    copy_host(root, target)
    print("observed", digest(target / "Http11.dll"))


def plain(root):
    tree = root / "source"
    tree.mkdir(parents=True)
    files = ["src/csharp", "comparison/boundary/csharp", "global.json", "Directory.Build.props"]
    data = subprocess.check_output(["git", "archive", PIN, *files], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], check=True, input=data)
    path = tree / "src/csharp/SocketWatch.cs"
    src = path.read_text()
    if second(instrument(src)) != instrument(second(src)):
        raise ValueError("observer differs from plain change")
    stock, two = root / "stock", root / "two"
    compile_project(tree / "comparison/boundary/csharp", stock)
    path.write_text(second(src))
    compile_project(tree / "src/csharp/Http11", two)
    copy_host(stock, two)
    for folder in (stock, two):
        print(folder.name, digest(folder / "Http11.dll"), digest(folder / "Store.dll"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("probe", "plain"))
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    (probe if args.kind == "probe" else plain)(args.root.resolve())
