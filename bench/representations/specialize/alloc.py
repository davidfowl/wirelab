"""Instrument disposable copies immediately before endpoint dispatch."""
import argparse
import csv
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from bench.representations.once import alloc, run
from bench.representations.once.selected import edit
from bench.representations.paths.build import build
from .build import prepare
from .run import workload


def instrument_csharp(server):
    # Both the original call and the borrowed branch can dispatch synchronously.
    source = server.read_text()
    markers = ("                var response = borrow\n", "                if (!await app.RespondAsync(")
    if sum(source.count(marker) for marker in markers) != 1:
        raise ValueError(f"Expected one dispatch in {server}")
    marker = next(marker for marker in markers if marker in source)
    server.write_text(source.replace(marker, "                Meter.Visit();\n" + marker) + alloc.CS)


def instrument(work, specialized):
    prepare(work, specialized)
    instrument_csharp(work / "src/csharp/Server.cs")
    rust = work / "src/rattle/src/endpoints.rs"
    marker = "        let Self::Route(_, endpoint) = self else { return None; };"
    edit(rust, marker, "        meter::visit();\n" + marker)
    allocator = Path(alloc.__file__).resolve().parents[1] / "rattle/alloc.rs"
    with rust.open("a") as file:
        file.write("\nmod meter {\n" + allocator.read_text() +
                   alloc.RS.replace("fn visit()", "pub(super) fn visit()") + "}\n")


def count(dest):
    workload()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["engine", "build", "case", "repeat", "bytes_per_exchange"])
    for engine in ["csharp", "rust"]:
        for version in ["before", "after"]:
            root = dest / version
            cmd = ["dotnet", root / "csharp/Example.dll"] if engine == "csharp" else [root / engine]
            for case in run.CASES:
                for repeat in range(2):
                    with TemporaryDirectory() as tmp, (Path(tmp) / "result").open("w+b") as log:
                        env = dict(os.environ, DOTNET_TieredCompilation="0")
                        with run.server([*cmd, str(run.PORT)], run.PORT, env=env, stderr=log):
                            run.drive(case, 81)
                        log.seek(0)
                        writer.writerow([engine, version, case, repeat, round(int(log.read()) / 4096, 2)])
                        sys.stdout.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, help="separate from timing builds")
    parser.add_argument("--build", type=Path, help="build using this baseline instead of running")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.build:
        build(args.build.resolve(), args.dest / "before", False, False, prepare=instrument)
        build(Path.cwd(), args.dest / "after", True, False, prepare=instrument)
    else:
        count(args.dest)
