"""Keep only the typed observations needed by the shared paired replay."""
import argparse
import csv
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path

from bench.dotnet.header_capacity.single import run as paired
from bench.dotnet.header_capacity.single.sockets import COLUMNS


def bdn(source):
    rows = []
    for case in source["Benchmarks"]:
        points = [dict(IterationMode="Workload", IterationStage="Actual",
                       IterationIndex=m["IterationIndex"], Operations=m["Operations"], Nanoseconds=m["Nanoseconds"])
                  for m in case["Measurements"]
                  if m["IterationMode"] == "Workload" and m["IterationStage"] == "Actual"]
        if any(type(m["IterationIndex"]) is not int for m in points):
            raise ValueError("expected integer iteration indices")
        rows.append(dict(Method=case["Method"], Parameters=case["Parameters"],
                         Memory=dict(BytesAllocatedPerOperation=case["Memory"]["BytesAllocatedPerOperation"]),
                         Measurements=points))
    return dict(Benchmarks=rows)


def summary(folder):
    with redirect_stdout(StringIO()) as output:
        paired.replay(folder)
    return output.getvalue()


def compact(source, target):
    expected = summary(source)
    target.mkdir()
    for name in ("builds", "sockets"):
        path = source / (name + ".json")
        builds = json.loads(path.read_text())
        keys = ("driver", "library") if name == "builds" else sorted(paired.ARTIFACTS)
        data = {label: {k: arm[k] for k in keys} for label, arm in builds.items()}
        (target / path.name).write_text(json.dumps(data, indent=2) + "\n")
    for i, arm in enumerate(("stock", "span", "span", "stock"), 1):
        path = source / f"{i}-{arm}.json"
        data = bdn(json.loads(path.read_text()))
        (target / path.name).write_text(json.dumps(data, indent=2) + "\n")
    with (target / "CPU.jsonl").open("x") as output:
        for line in (source / "CPU.jsonl").read_text().splitlines():
            row = json.loads(line)
            keys = ("name", "count", "cpuTicks", "elapsedTicks", "bytes", "peakBytes")
            samples = [{k: sample[k] for k in keys} for sample in row["samples"]]
            print(json.dumps(dict(pair=row["pair"], build=row["build"], samples=samples)), file=output)
    for name in ("aa.csv", "ab.csv"):
        with (source / name).open(newline="") as stream, (target / name).open("x", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            for row in csv.DictReader(stream):
                if row["server"] not in ("before", "after"):
                    raise ValueError("wrong benchmark arm")
                writer.writerow({k: v if k == "server" else int(v) for k, v in row.items()})
    if summary(target) != expected:
        raise ValueError("replay changed during export")
    print(expected, end="")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions")
    compact(args.source, args.target)
