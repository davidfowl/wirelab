"""Force a real public handler to receive the same 4 KiB field at different read widths."""
import argparse
import csv
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from bench.csharp.scans.repeat import compare

WIDTHS = [8192, 2048, 64, 16]
PROBE = Path(__file__).resolve().parents[2] / "csharp"


def build(folder, libraries):
    # Use one driver for both libraries. Only vary ScanInput's fragment size.
    exchange = (PROBE / "Exchange.cs").read_text()
    start = exchange.index('        yield return new("links"')
    end = exchange.index("\n    }", start)
    cases = "".join(f'        yield return new("{n}", 1, 4096, {n}, path, "X-Pad", label);\n'
                    for n in WIDTHS)
    (folder / "Exchange.cs").write_text(exchange[:start] + cases + exchange[end:])
    program = (PROBE / "Program.cs").read_text()
    (folder / "Program.cs").write_text(program[:program.index("if (args")] +
                                       program[program.index("// Exercise the public connection API."):])
    project = (PROBE / "AllocationProbe.csproj").read_text().replace(
        '<ProjectReference Include="../../src/csharp/Http11/Http11.csproj" />',
        '<Reference Include="Http11"><HintPath>Http11.dll</HintPath></Reference>')
    (folder / "AllocationProbe.csproj").write_text(project)
    shutil.copyfile(libraries / "before/csharp/Http11.dll", folder / "Http11.dll")
    subprocess.run(["dotnet", "build", "-c", "Release", "-o", folder / "driver"],
                   cwd=folder, check=True, stdout=sys.stderr)
    for label in ("before", "after"):
        shutil.copytree(folder / "driver", folder / label)
        shutil.copyfile(libraries / label / "csharp/Http11.dll", folder / label / "Http11.dll")


def measure(libraries):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        build(folder, libraries)
        writer = None
        labels = ["before", "after"]
        for trial in range(1, 17):
            for label in labels:
                output = subprocess.check_output(["dotnet", folder / label / "AllocationProbe.dll", "128"],
                                                 text=True, env=dict(os.environ, DOTNET_TieredCompilation="0"))
                for row in csv.DictReader(io.StringIO(output)):
                    sample = dict(server=label, trial=trial, **row)
                    if writer is None:
                        writer = csv.DictWriter(sys.stdout, fieldnames=list(sample), lineterminator="\n")
                        writer.writeheader()
                    writer.writerow(sample)
                sys.stdout.flush()
            labels.reverse()


def summary(path):
    with path.open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 32 * len(WIDTHS)
    for row in rows:
        assert int(row["requests"]) == 8192 and int(row["cpu_ticks"]) > 0
        assert int(row["total_alloc"]) == sum(int(row[k + "_alloc"]) for k in ("receive", "handler", "send", "other"))
    assert len({(r["read_bytes"], r["write_bytes"], r["writes"]) for r in rows}) == 1
    for width in WIDTHS:
        samples = [row for row in rows if row["workload"] == str(width)]
        before, after, slower, beyond = compare(samples)
        print(width, "byte reads, CPU µs/exchange", round(before, 3), round(after, 3),
              "slower groups", slower, "beyond both gaps", beyond,
              "allocated bytes", sorted({int(r["total_alloc"]) / 8192 for r in samples}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("libraries", type=Path)
    args = parser.parse_args()
    measure(args.libraries.resolve())
