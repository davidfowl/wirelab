"""Measure the production line reader from two separate release builds."""
import argparse
import csv
import os
from pathlib import Path
from statistics import median
import subprocess

HERE = Path(__file__).resolve().parent
COLUMNS = ["case", "pairs", "line_bytes", "reads", "input_bytes", "split_bytes",
           "allocated_bytes", "cpu_ns", "elapsed_ns"]
HEADER = ["round", "order", "build", *COLUMNS]
# Operations, first line length and reads per operation in Program.cs order.
CASES = {
    "tiny": (524288, 4, 1),
    "tiny-split": (524288, 4, 2),
    "long": (131072, 4096, 1),
    "long-halves": (32768, 4096, 2),
    "long-64": (16384, 4096, 64),
    "long-cr-lf": (32768, 4096, 2),
    "long-byte": (1024, 4096, 4098),
}
ROUNDS = 6


def schedule():
    for block in range(1, ROUNDS + 1):
        labels = ("before", "after") if block % 2 else ("after", "before")
        for order, label in enumerate(labels, 1):
            yield block, order, label


def build(root, project, work, label):
    path = work / label
    subprocess.run(["dotnet", "build", "-c", "Release", "--nologo", "--artifacts-path", path,
                    f"-p:RestoreSources={work / 'empty'}", root / project], cwd=root, check=True)


def compare(work, out, cpu):
    probe = work / "probe/bin/Reader/release/Reader.dll"
    env = dict(os.environ, DOTNET_TieredCompilation="0")
    with out.open("w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(HEADER)
        for block, order, label in schedule():
            dll = work / label / "bin/Http11/release/Http11.dll"
            text = subprocess.check_output(["taskset", "-c", str(cpu), "dotnet", probe, dll],
                                           text=True, env=env)
            rows = list(csv.reader(text.splitlines()))
            if len(rows) != len(CASES) or any(len(r) != len(COLUMNS) for r in rows):
                raise RuntimeError("incomplete result")
            writer.writerows([block, order, label, *r] for r in rows)
            file.flush()
            print(f"Round {block} {label}", flush=True)


def checked_rows(path):
    with Path(path).open(newline="") as file:
        reader = csv.reader(file, strict=True)
        if next(reader, None) != HEADER:
            raise ValueError("unexpected reader header")
        for block, order, label in schedule():
            for case, shape in CASES.items():
                row = next(reader, [])
                expected = [str(block), str(order), label, case, *map(str, shape)]
                if len(row) != len(HEADER) or row[:7] != expected:
                    raise ValueError(f"expected round {block} order {order} {label} {case} {shape}")
                if any(not x.isascii() or not x.isdecimal() for x in row[7:]):
                    raise ValueError(f"invalid measurements at row {reader.line_num}")
                sample = dict(zip(HEADER, row, strict=True))
                if any(int(sample[k]) == 0 for k in ("input_bytes", "cpu_ns", "elapsed_ns")):
                    raise ValueError(f"missing capacity or timing at row {reader.line_num}")
                yield sample
        if next(reader, None) is not None:
            raise ValueError("extra reader rows")


def report(path):
    rows = list(checked_rows(path))
    for case in CASES:
        subset = [row for row in rows if row["case"] == case]
        print(case)
        for metric in ["cpu_ns", "elapsed_ns", "allocated_bytes", "input_bytes", "split_bytes"]:
            def values(label):
                return [int(r[metric]) / (1 if metric in ("input_bytes", "split_bytes") else int(r["pairs"]))
                        for r in subset if r["build"] == label]
            old, new = values("before"), values("after")
            print(f"  {metric} {median(old):.2f} -> {median(new):.2f}", end="")
            if metric.endswith("_ns"):
                ratios = [b / a - 1 for a, b in zip(old, new, strict=True)]
                print(f" paired {median(ratios):+.1%} ({sum(r < 0 for r in ratios)}/{len(ratios)} lower)", end="")
            print()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpu", type=int, default=2)
    args = parser.parse_args()
    scratch = args.work.resolve()
    (scratch / "empty").mkdir(parents=True, exist_ok=True)
    build(HERE, "Reader.csproj", scratch, "probe")
    for name, root in [("before", args.before), ("after", args.after)]:
        build(root.resolve(), "src/csharp/Http11/Http11.csproj", scratch, name)
    compare(scratch, args.output, args.cpu)
    report(args.output)
