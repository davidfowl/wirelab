"""Build general and specialized endpoint consumers in disposable source copies."""
import argparse
from pathlib import Path
import shutil

from bench.representations.once.selected import edit
from bench.representations.paths.build import build


def prepare(work, specialized):
    root = Path(__file__).resolve().parent
    if not specialized:
        root = root.parent / "endpoints"
    for dest, source in [("examples/csharp/Program.cs", "Routes.cs"),
                         ("examples/blood/main.blood", "blood/main.blood"),
                         ("src/rattle/examples/hello.rs", "routes.rs")]:
        shutil.copyfile(root / source, work / dest)
    namespace = "specialize_bench" if specialized else "endpoint_bench"
    edit(work / "examples/blood/main.blood", f"namespace {namespace}", "namespace example")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--native", action="store_true", help="native Rattle timing only, no proof verdict")
    args = parser.parse_args()
    for version, root in [("before", args.baseline.resolve()), ("after", Path.cwd())]:
        if args.only is None or args.only == version:
            build(root, args.dest / version, version == "after", args.native, prepare=prepare)
