"""Four placements of two reads per GET, on three private Release builds."""
import argparse
import csv
from itertools import permutations
import os
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from ..edit import ARMS, PIN, edit

MODES = {"inline": 0, "first": 1, "field": 1, "both": 2}
HEADER = "round,arm,mode,connections,requests,reads,registrations,suspensions,replies,allocated_bytes,cpu_ticks"


def instrument(file):
    # Keep the pinned peer, stream, registration, request and exact reply checks.
    source = file.read_text()
    for old, new in (
        ("Rounds = 128", "Rounds = 1024"),
        ("MaxRequests = Batch", "MaxRequests = Batch, Metrics = new ServerMetrics()"),
        ("Repeat(32);", """const int warmup = 128;
        Repeat(warmup);
        using var process = System.Diagnostics.Process.GetCurrentProcess();
        var cpu = process.TotalProcessorTime;"""),
        ('Console.WriteLine($"{mode}', '''long ticks = (process.TotalProcessorTime - cpu).Ticks;
        foreach (var outcome in Enum.GetValues<ExchangeOutcome>())
        {
            int expected = outcome == ExchangeOutcome.Completed ? (warmup + Rounds) * Batch : 0;
            if (options.Metrics[outcome] != expected) throw new InvalidDataException(outcome.ToString());
        }
        Console.WriteLine($"{mode}'''),
        ('{allocated}");', '{allocated},{ticks}");'),
        ('allocated_bytes");', 'allocated_bytes,cpu_ticks");'),
    ):
        if source.count(old) != 1:
            raise ValueError(f"review pinned probe: {old}")
        source = source.replace(old, new)
    file.write_text(source)


def build(root):
    archive = subprocess.check_output(["git", "archive", PIN, "global.json", "Directory.Build.props",
                                       "src/csharp", "bench/csharp/AllocationProbe.csproj",
                                       "bench/csharp/Exchange.cs", "bench/csharp/SuspendedReadProbe.cs"])
    for arm in ARMS:
        with TemporaryDirectory() as temp:
            tree = Path(temp)
            subprocess.run(["tar", "-x"], cwd=tree, input=archive, check=True)
            edit(tree, arm)
            project = tree / "bench/csharp"
            instrument(project / "SuspendedReadProbe.cs")
            (project / "Program.cs").write_text("SuspendedReadProbe.Run();\n")
            subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                            "-v:q", "-o", root / arm], cwd=project, check=True)


def schedule():
    for number, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            yield str(number), arm


def capture(root):
    print(HEADER, flush=True)
    for number, arm in schedule():
        lines = subprocess.check_output(["dotnet", root / arm / "AllocationProbe.dll"], text=True,
                                        env=dict(os.environ, DOTNET_TieredCompilation="0")).splitlines()
        if lines[0] != HEADER.split(",", 2)[2]:
            raise ValueError(lines[0])
        for line in lines[1:]:
            print(number, arm, line, sep=",", flush=True)


def report(path):
    data = {}
    with path.open() as stream:
        reader = csv.reader(stream)
        if next(reader) != HEADER.split(","):
            raise ValueError("header")
        for key, row in zip(((n, arm, mode) for n, arm in schedule() for mode in MODES), reader, strict=True):
            requests = 64 * 1024
            waits = requests * MODES[key[2]]
            if tuple(row[:3]) != key or list(map(int, row[3:-2])) != [
                    1024, requests, 2 * requests, waits, waits, requests]:
                raise ValueError(row)
            allocated, cpu = map(int, row[-2:])
            if min(allocated, cpu) <= 0:
                raise ValueError(row)
            data[key] = allocated / requests, cpu * 100 / requests
    print("mode arm median B/GET and CPU ns/GET, paired median differences vs stock")
    for mode in MODES:
        for arm in ARMS:
            values = [data[str(n), arm, mode] for n in range(1, 7)]
            changes = []
            for n, (allocation, cpu) in enumerate(values, 1):
                stock_bytes, stock_cpu = data[str(n), "stock", mode]
                changes.append((allocation - stock_bytes, cpu - stock_cpu))
            print(mode, arm, *(round(median(col), 2) for group in (values, changes) for col in zip(*group)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("build", "capture", "report"))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    {"build": build, "capture": capture, "report": report}[args.command](args.path.resolve())
