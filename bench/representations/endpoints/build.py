"""Build the path-projected baseline or an endpoint consumer with identical server limits."""
import argparse
from pathlib import Path
import shutil

from bench.representations.once.selected import edit
from bench.representations.paths.build import build, configure


def prepare(work, endpoints):
    cs = work / "examples/csharp/Program.cs"
    blood = work / "examples/blood/main.blood"
    rust = work / "src/rattle/examples/hello.rs"
    if endpoints:
        for dest, source in [(cs, "Routes.cs"), (blood, "blood/main.blood"), (rust, "routes.rs")]:
            shutil.copyfile(Path(__file__).parent / source, dest)
        edit(blood, "namespace endpoint_bench", "namespace example")
        return
    configure(work, True)
    edit(cs, "    Port =", "    MaxBodyBytes = 8192, MaxBufferedBodyBytes = 8192,\n    Port =")
    edit(blood, "wire.ServerOptions {}", "wire.ServerOptions { max_body_bytes: 8192, max_buffered_body_bytes: 8192 }")
    edit(rust, "    let server = Server::bind", """    options.max_body_bytes = 8192;
    options.max_buffered_body_bytes = 8192;
    let server = Server::bind""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only", choices=["before", "after"])
    parser.add_argument("--native", action="store_true", help="native Rattle O3 timing builds only, without a proof verdict")
    args = parser.parse_args()
    for version, root in [("before", args.baseline.resolve()), ("after", Path.cwd())]:
        if args.only is None or args.only == version:
            build(root, args.dest / version, version == "after", args.native, prepare=prepare)
