"""Compare registration policies within one revision. Run from the candidate checkout."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.representations.once import alloc, run
from bench.representations.once.selected import edit
from bench.representations.paths import build
from .run import workload


def compile_controls(base, dest):
    dest.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for tree in ("examples/blood", "examples/csharp", "src/blood", "src/csharp", "src/rattle/examples"):
            shutil.copytree(base / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj", ".blood"))
        shutil.copyfile(base / "global.json", work / "global.json")
        (work / "workspace.blood").write_text('Workspace { members: ["src/blood", "examples/blood"] }\n')
        program = work / "examples/csharp/Program.cs"
        blood = work / "examples/blood/main.blood"
        original = blood.read_text()
        for size in [0, 1, 64]:
            build.configure(work, size != 0)
            if size > 1:
                rows = [f'wire.PathHeader {{ path: "/cold{i}", header: "X-Trace" }}' for i in range(1, size)]
                edit(blood, '[wire.PathHeader', '[' + ', '.join(rows) + ', wire.PathHeader')
            subprocess.run(["blood", "build", "-o", dest / f"blood{size}"], cwd=blood.parent, check=True)
            blood.write_text(original)
            for path in (program, work / "src/rattle/examples/hello.rs"):
                shutil.copyfile(base / path.relative_to(work), path)
        source = Path(__file__).with_name("Controls.cs").read_text()
        for folder in ("csharp", "meter"):
            if folder == "meter":
                source = source.replace("    return new(Replies.Hello);", "    Meter.Visit();\n    return new(Replies.Hello);")
                source = source.replace("    int seen = 0;", "    Meter.Visit();\n    int seen = 0;") + alloc.CS
            program.write_text(source)
            subprocess.run(["dotnet", "build", "examples/csharp", "-c", "Release", "-o", dest / folder],
                           cwd=work, check=True)


def study(dest, engine, rounds):
    workload()
    if engine == "blood":
        modes = [("global", 0), ("paths", 1), ("paths", 64)]
        cases = ["small", "many", "wide", "echo"]
    else:
        modes = [(m, n) for n in (1, 64) for m in ("paths", "lookup", "shared", "both")]
        cases = ["small", "fixed", "echo"]
    signatures = {}
    with (dest / f"{engine}-controls.csv").open("w") as stream:
        output = csv.writer(stream, lineterminator="\n")
        output.writerow("pair,mode,size,case,n,cpu_ns,warm_kib,rss_kib,private_dirty_kib,p50_us,p99_us,signature".split(","))
        for pair in range(6):
            for case in cases[pair % len(cases):] + cases[:pair % len(cases)]:
                for mode, size in modes[::1 if pair % 2 == 0 else -1]:
                    os.environ.update(TABLE=str(size), MODE=mode)
                    row = run.measure(dest, engine if engine == "csharp" else f"blood{size}", case, rounds)
                    assert signatures.setdefault(case, row[-1]) == row[-1]
                    output.writerow((pair, mode, size, case, *row))
                    stream.flush()
    if engine == "csharp":
        with (dest / "control-alloc.csv").open("w") as stream:
            output = csv.writer(stream, lineterminator="\n")
            output.writerow(["mode", "size", "case", "bytes_per_exchange"])
            for mode, size in modes:
                for case in cases:
                    env = dict(os.environ, MODE=mode, TABLE=str(size), DOTNET_TieredCompilation="0")
                    with TemporaryDirectory() as tmp, (Path(tmp) / "result").open("w+b") as log:
                        with run.server(["dotnet", dest / "meter/Example.dll", str(run.PORT)], run.PORT,
                                        env=env, stderr=log):
                            run.drive(case, 81)
                        log.seek(0)
                        output.writerow([mode, size, case, round(int(log.read()) / 4096, 2)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--build", type=Path, help="clean checkout of the control revision")
    parser.add_argument("--engine", choices=["blood", "csharp"])
    parser.add_argument("--rounds", type=int, default=64)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("use positive rounds with assertions enabled")
    if args.build:
        compile_controls(args.build.resolve(), args.output.resolve())
    if args.engine:
        study(args.output.resolve(), args.engine, args.rounds)
