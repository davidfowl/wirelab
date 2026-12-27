"""Check the two heap captures against the measured stores and both control launches."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from bench.csharp.idle_buffers.capacity.run import MEASURE
from bench.scale.idle.report import require
from .. import report as sustained
from ..receive.report import records, small_groups
from ..split.live.report import check
from .build import ARMS
from .measure import HERE, schedule


def identity(row):
    value = tuple(row[k] for k in ("library", "app", "client"))
    require(all(re.fullmatch("[0-9a-f]{64}", v) for v in value), "invalid fingerprint")
    return value


def graphs(captures, rows):
    builds = {name: identity(rows[1, key, 1]) for name, key in (("stock", "stock"), ("split", "lazy"))}
    require(len(captures) == 2, "expected two independent captures")
    for data in captures:
        require(set(data) == set(ARMS), "missing capture")
        for name, row in data.items():
            check(row)
            require(row["checked"] == 20000 and row["groups"]["wire"]["Count"] == 1000,
                    "wrong warm population")
            current = identity(row)
            require(current == builds.setdefault(name, current) and current[2] == builds["stock"][2],
                    "different store or client")
    require(len({v[0] for v in builds.values()}) == len(ARMS), "duplicate library")


def prompts(samples):
    # Reuse the four-sender validator with its original candidate label.
    controls, result, mapped = {}, {}, []
    for key, row in zip(schedule(), samples, strict=True):
        name = key[2]
        require(row["server"] == name, "wrong probe")
        current = identity(row)
        require(controls.setdefault(name, current) == current, "changed probe")
        mapped.append(dict(row, server="direct" if name == "split" else name))
        result[key] = row
    small_groups(mapped)
    require(controls["repeat"] == controls["stock"] and controls["stock"][2] == controls["split"][2],
            "different control or client")
    return result


def report(folder):
    rows, quiet = sustained.read(records(folder / "trials.jsonl"), records(folder / "idle.jsonl"))
    samples = prompts(records(folder / "prompt.jsonl"))
    captures = [json.loads((folder / file).read_text()) for file in ("initial.json", "profiles.json")]
    graphs(captures, rows)
    print("parked store, live bytes, continuation bytes")
    for data in captures:
        for name in ARMS:
            print(name, data[name]["bytes"], data[name]["groups"]["continuations"]["Bytes"])
    print("Sustained driver calls split 'lazy'")
    sustained.report(rows, quiet)
    print("four senders, bytes, build, CPU us/GET, allocated B/GET, PSS MiB, p99 us, GET/s")
    for size in sorted({k[1] for k in samples}):
        for name in ("stock", "split", "repeat"):
            selected = [v for (_, s, n), v in samples.items() if (s, n) == (size, name)]
            values = [(v["cpu_ns"] / MEASURE / 1000, v["allocated"] / MEASURE, v["pss_kib"] / 1024,
                       float(v["p99_us"]), MEASURE * 1e9 / int(v["wall_ns"])) for v in selected]
            print(size, name, *(round(median(col), 2) for col in zip(*values)))
        for metric in ("cpu_ns", "allocated"):
            ratios = [2 * samples[i, size, "split"][metric] /
                      (samples[i, size, "stock"][metric] + samples[i, size, "repeat"][metric])
                      for i in range(1, 4)]
            print(metric, "vs paired mean", [round(r, 3) for r in ratios])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    report(parser.parse_args().folder)
