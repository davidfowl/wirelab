"""Does the CPU cost of the first quiet window persist on the same sockets?"""
import argparse
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from bench.scale.active.run import plan
from .report import counters, rates, require, waves
from .run import PAUSE_SECONDS, burst, fresh, launch

DOTNET = ("C#", "Kestrel")
WINDOWS = 3


def capture(rounds, go, nginx):
    with tempfile.TemporaryDirectory() as folder:
        client = Path(folder) / "active"
        source = Path(__file__).parents[1] / "active/main.go"
        subprocess.run(["go", "build", "-o", client, source], check=True)
        for n, _, name in plan(rounds, DOTNET, [100]):
            row = dict(server=name, round=n, clients=100)
            with launch(name, 100, go, nginx) as (port, pids):
                burst(row, client, port, pids, windows=WINDOWS)
                fresh(port)
            print(json.dumps(row, separators=(",", ":")), flush=True)


def compare(row):
    require(row["status"] == "ok", "incomplete control")
    samples = [row["quiet"], *row["later"]]
    require(len(samples) == WINDOWS, "missing window")
    for sample in samples:
        counters(sample, PAUSE_SECONDS, 1)
    waves(row)
    return [rates(s)[0] for s in samples]


def report(lines, rounds):
    results = {name: [] for name in DOTNET}
    for expected, row in zip(plan(rounds, DOTNET, [100]), map(json.loads, lines), strict=True):
        require(expected == (row["round"], row["clients"], row["server"]), "unexpected control")
        results[row["server"]].append(compare(row))
    for name, runs in results.items():
        print(name, "median CPU ms/s", *(round(median(s), 3) for s in zip(*runs)),
              "last lower than first", sum(run[-1] < run[0] for run in runs), "/", rounds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--nginx", type=Path)
    args = parser.parse_args()
    if not __debug__ or args.rounds < 1:
        parser.error("requires assertions and at least one round")
    if args.read:
        report(args.read.read_text().splitlines(), args.rounds)
    else:
        if not (args.nginx and args.go_origin):
            parser.error("supply the same --go-origin and --nginx as the matrix for host setup")
        capture(args.rounds, args.go_origin, args.nginx)
