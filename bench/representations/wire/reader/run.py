"""Measure the checked wire reader in a disposable release build."""
import argparse
import csv
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import sys

from bench.library import process_clock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
MODES = ("search", "length", "try", "line", "repeat", "refill", "split", "crlf")


def build(work):
    for name in ("global.json", "Directory.Build.props"):
        shutil.copyfile(ROOT / name, work / name)
    src = work / "src/csharp"
    shutil.copytree(ROOT / "src/csharp", src, dirs_exist_ok=True, ignore=shutil.ignore_patterns("bin", "obj"))
    shutil.copyfile(HERE / "Reader.cs", src / "Http11/Reader.cs")
    subprocess.run(["dotnet", "build", "src/csharp/Http11", "-c", "Release", "-o", work / "out",
                    "-p:OutputType=Exe", "-p:AllowUnsafeBlocks=false", "-p:UseSharedCompilation=false",
                    f"-p:RestoreSources={work / 'empty'}"], cwd=work, check=True)


def sample(work, cycle):
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    with subprocess.Popen(["dotnet", work / "out/Http11.dll", str(cycle)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True, env=env) as proc:
        clock = process_clock(proc.pid)
        for length in (12, 4096):
            for case in MODES[cycle:] + MODES[:cycle]:
                if proc.stdout.readline().strip() != "ready":
                    raise RuntimeError("warmup failed")
                start = clock()
                print(file=proc.stdin, flush=True)
                done = proc.stdout.readline().strip()
                cpu = clock() - start
                if done != "done" or cpu <= 0:
                    raise RuntimeError("missing result")
                print(file=proc.stdin, flush=True)
                row = proc.stdout.readline().strip().split(",")
                if len(row) != 7 or row[:2] != [str(length), case]:
                    raise ValueError(row)
                yield [cycle, *row, cpu]
        if proc.wait(10) or proc.stdout.read():
            raise RuntimeError("unexpected exit")


def report(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    expected = [(r, n, m) for r in range(len(MODES)) for n in (12, 4096)
                for m in MODES[r:] + MODES[:r]]
    if [(int(r["round"]), int(r["length"]), r["mode"]) for r in rows] != expected:
        raise ValueError("missing or out-of-order measurements")
    print("length mode cpu_ns wall_ns allocated_bytes per line")
    for length in (12, 4096):
        cpu = {}
        for mode in MODES:
            data = [r for r in rows if r["mode"] == mode and int(r["length"]) == length]
            count = (2097152 if length == 12 else 262144) // (4 if mode in MODES[5:] else 1)
            for row in data:
                if (int(row["n"]) != count or int(row["input_bytes"]) != 8192 or
                        int(row["split_bytes"]) != (8192 if mode in ("split", "crlf") else 0) or
                        min(int(row["cpu_ns"]), int(row["wall_ns"])) <= 0 or int(row["allocated_bytes"]) < 0):
                    raise ValueError(row)
            cpu[mode] = [int(r["cpu_ns"]) / count for r in data]
            print(length, mode, *(round(median(int(r[k]) / count for r in data), 2)
                                  for k in ("cpu_ns", "wall_ns", "allocated_bytes")))
        pairs = list(zip(cpu["line"], cpu["repeat"], cpu["try"], strict=True))
        change = median(100 * (2 * t / (a + b) - 1) for a, b, t in pairs)
        gap = median(200 * abs(a - b) / (a + b) for a, b, _ in pairs)
        wins = sum(t < min(a, b) for a, b, t in pairs)
        print(f"try vs line CPU {change:+.1f}%, control gap {gap:.1f}%, below both {wins}/{len(pairs)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["build", "run", "report"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    path = args.path.resolve()
    if args.mode == "build":
        path.mkdir(parents=True, exist_ok=True)
        build(path)
    elif args.mode == "run":
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow("round,length,mode,n,allocated_bytes,wall_ns,input_bytes,split_bytes,cpu_ns".split(","))
        for cycle in range(len(MODES)):
            writer.writerows(sample(path, cycle))
    else:
        report(path)
