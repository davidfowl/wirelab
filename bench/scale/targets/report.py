"""Compare the existing four-sender CPU records without starting any servers."""
import csv
from fractions import Fraction
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
CASES = {"3 B": (3, 4, 40000), "64 KiB": (65536, 4, 20000),
         "1 MiB": (1048576, 4, 2000), "100 open": (3, 100, 40000),
         "1000 open": (3, 1000, 40000)}
SERVERS = ("Blood", "Rattle", "C#", "nginx", "nginx x4", "Kestrel", "Go", "Node")
ROUNDS = {"watch": 10, "short": 5, "warm": 7}


def read(name):
    with (ROOT / name).open(newline="") as stream:
        return list(csv.DictReader(stream))


def checked(original, later):
    data = {}
    for rows, first in ((original, True), (later, False)):
        for row in rows:
            case, server = row["case"], row["server"]
            if case not in CASES or server not in SERVERS:
                raise ValueError("unknown workload or server")
            if tuple(int(row[k]) for k in ("body_bytes", "connections", "requests")) != CASES[case]:
                raise ValueError("workload changed")
            if first:
                series = "watch"
            else:
                warmup = row["warmup"]
                if warmup == "standard":
                    series = "short"
                elif warmup == ("20000" if case == "1 MiB" else "200000"):
                    series = "warm"
                else:
                    raise ValueError("unexpected warmup")
                if row["build"] == "before" and server == "C#":
                    server = "C# before"
                elif row["build"] != "after":
                    raise ValueError("unexpected build")
            trial = int(row["trial" if first else "round"])
            key = series, case, trial, server
            if key in data:
                raise ValueError("duplicate observation")
            cpu = Fraction(row["cpu_us_per_request"])
            if cpu <= 0:
                raise ValueError("missing process CPU")
            data[key] = cpu

    expected = {(series, case, i, server) for series, n in ROUNDS.items()
                for case in CASES for i in range(1, n+1)
                for server in (SERVERS if series == "watch" else (*SERVERS, "C# before"))}
    if data.keys() != expected:
        raise ValueError("incomplete rounds")
    return data


def compare(data, series, case, server, reference):
    def values(name):
        return [data[series, case, i, name] for i in range(1, ROUNDS[series] + 1)]

    left, right = values(server), values(reference)
    paired = median(x / y for x, y in zip(left, right, strict=True))
    verdict = "lower" if 10 * paired <= 9 else "higher" if 10 * paired >= 11 else "tie"
    return median(left), median(right), sum(x < y for x, y in zip(left, right)), paired, verdict


if __name__ == "__main__":
    samples = checked(read("watch.csv"), read("csharp-watch.csv"))
    output = csv.writer(sys.stdout, lineterminator="\n")
    output.writerow(("series", "case", "server", "reference", "cpu_us", "reference_us",
                     "lower_rounds", "rounds", "paired_percent", "result"))
    for series, rounds in ROUNDS.items():
        for case in CASES:
            for server in ("Blood", "Rattle", "C#"):
                for ref in ("nginx x4", "nginx"):
                    a, b, lower, paired, result = compare(samples, series, case, server, ref)
                    output.writerow((series, case, server, ref, float(a), float(b), lower,
                                     rounds, f"{float(100 * (paired - 1)):+.2f}", result))
