"""Summarize checked samples. Pair comparisons within the same case and table size."""
import argparse
import csv
from pathlib import Path
from statistics import median

from bench.representations.once.report import report
from .run import run, workload


def controls(path, engine):
    with path.open() as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == (72 if engine == "blood" else 144)
    for case in dict.fromkeys(r["case"] for r in rows):
        group = [r for r in rows if r["case"] == case]
        assert len({r["signature"] for r in group}) == 1
        assert all(int(r["n"]) == 4096 for r in group)
        data = {(r["mode"], r["size"], int(r["pair"])): r for r in group}
        for mode, size in dict.fromkeys((r["mode"], r["size"]) for r in group):
            base = ("global", "0") if engine == "blood" else ("paths", size)
            print(engine, case, mode, size, end=" ")
            for key in ("cpu_ns", "rss_kib", "p99_us"):
                a, b = [[float(data[m, n, i][key]) for i in range(6)] for m, n in [base, (mode, size)]]
                paired = [100 * (x / y - 1) for x, y in zip(b, a)]
                print(f"{median(b):.1f} ({median(paired):+.1f}%)", end=" ")
            print()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("samples", type=Path)
    root = cli.parse_args().samples.resolve()
    workload()
    for engine in ("blood", "csharp"):
        controls(root / "controls" / f"{engine}-controls.csv", engine)
    for name in ("blood", "native", "csharp"):
        path = root / f"{name}.csv"
        if path.exists():
            report(path, [name], list(run.CASES))
    for size in (1, 64):
        path = root / "controls" / f"wide-{size}.csv"
        if path.exists():
            report(path, ["blood"], ["wide"], 32768)
    for engine, case in (("blood", "small"), ("native", "echo")):
        path = root / f"{engine}-{case}.csv"
        if path.exists():
            report(path, [engine], [case], 32768)
    if (root / "csharp-post.csv").exists():
        report(root / "csharp-post.csv", ["csharp"], ["echo", "fixed"], 16384)
