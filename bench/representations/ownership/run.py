"""Run each experiment in disposable copies, with identical copies for timing controls."""
import argparse
import csv
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.library import process_clock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
VARIANTS = {"direct": ("direct",), "before": (), "upload": ("upload",), "borrow": ("borrow",), "status": ("status",),
            "transfer": ("transfer",), "both": ("status", "transfer")}
ROLES = {"client": ("before", "status", "copy", "both", "transfer"),
         "upload": ("before", "upload", "copy"),
         "server": ("before", "borrow", "copy", "direct")}


def variants(first):
    return {**ROLES, "server": ("before", "borrow", "copy")} if first else ROLES


def build(output, name):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        for file in ("global.json", "Directory.Build.props"):
            shutil.copyfile(ROOT / file, work / file)
        shutil.copytree(ROOT / "src/csharp", work / "src/csharp", ignore=shutil.ignore_patterns("obj", "bin"))
        for change in VARIANTS[name]:
            subprocess.run(["git", "apply", str(HERE / (change + ".patch"))], cwd=work, check=True)
        project = work / "bench/clients/csharp"
        project.mkdir(parents=True)
        shutil.copyfile(ROOT / "bench/clients/csharp/Clients.csproj", project / "Meter.csproj")
        for file in ("Program.cs", "ServerProbe.cs", "ClientProbe.cs", "UploadProbe.cs", "PoolMeter.cs"):
            shutil.copyfile(HERE / file, project / file)
        shutil.copyfile(ROOT / "tests/library/csharp/TestConnection.cs", project / "TestConnection.cs")
        scaffold = (ROOT / "bench/csharp/Exchange.cs").read_text()
        offset = scaffold.index("abstract class ProbeStream : Stream")
        (project / "Stream.cs").write_text("using System.Buffers.Text;\n" + scaffold[offset:])
        subprocess.run(["dotnet", "build", project, "-c", "Release", "-o", output / name,
                        "-p:AllowUnsafeBlocks=false", "-p:UseSharedCompilation=false"],
                       cwd=work, stdout=sys.stderr, check=True)


def orders(builds):
    for order in (builds, builds[::-1]):
        for i in range(len(order)):
            yield order[i:] + order[:i]


def measure(output, role, name):
    variant = "before" if name == "copy" else name
    args = ["dotnet", output / variant / "Meter.dll", role]
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    with subprocess.Popen(args, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            cpu = process_clock(proc.pid)
            for _ in range({"client": 5, "server": 7, "upload": 3}[role]):
                if proc.stdout.readline().strip() != "ready":
                    raise RuntimeError("warmup failed")
                start = cpu()
                print(file=proc.stdin, flush=True)
                done = proc.stdout.readline().strip()
                used = cpu() - start
                if done != "done" or used <= 0:
                    raise RuntimeError("incomplete measurement")
                print(file=proc.stdin, flush=True)
                side, case, batch, count, allocated, wall = proc.stdout.readline().strip().split(",")
                if side != role or int(count) != 16384 or min(int(wall), int(allocated)) <= 0:
                    raise ValueError("unexpected sample")
                yield case, batch, count, allocated, wall, used
            if proc.wait(10) or proc.stdout.read():
                raise RuntimeError("unexpected exit")
        finally:
            proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=("build", "run", "pool"))
    parser.add_argument("--first", action="store_true", help="repeat the earlier schedule without direct")
    args = parser.parse_args()
    output = args.output.resolve()
    if args.mode == "build":
        for name in VARIANTS:
            build(output, name)
        return
    writer = csv.writer(sys.stdout, lineterminator="\n")
    if args.mode == "pool":
        writer.writerow("build,case,count,rents,capacity,peak".split(","))
        for name in ("before", "upload"):
            lines = subprocess.check_output(["dotnet", output / name / "Meter.dll", "pool"], text=True,
                                            env=dict(os.environ, DOTNET_TieredCompilation="0")).splitlines()
            if len(lines) != 6:
                raise RuntimeError("incomplete pool report")
            for i in range(0, len(lines), 2):
                role, case, batch, count, _, _ = lines[i + 1].split(",")
                if role != "upload" or batch != "1":
                    raise ValueError("unexpected pool sample")
                writer.writerow([name, case, count, *lines[i].split(",")])
        return
    writer.writerow("role,round,order,build,case,batch,count,allocated,wall_ns,cpu_ns".split(","))
    for role, builds in variants(args.first).items():
        for cycle, order in enumerate(orders(builds)):
            for i, name in enumerate(order):
                for sample in measure(output, role, name):
                    writer.writerow([role, cycle, i, name, *sample])
                sys.stdout.flush()


if __name__ == "__main__":
    main()
