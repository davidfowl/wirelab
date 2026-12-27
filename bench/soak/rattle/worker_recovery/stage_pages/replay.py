"""Check all cold starts and pair active fixed server CPU before rounding."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle.retention import fixed
from ..fixed_stage import controls
from ..guarded_residency import replay as bands
from ..paired_pages import replay as paired
from ..report import require
from .capture import ARMS, HERE, pins

MODES = paired.pages.MODES


def costs(samples):
    require((fixed.ROUNDS, fixed.SLOTS, run.STEADY, run.LARGEST) == (3, 8, 20, 4 << 20),
            "fixed workload changed")
    rows = {}
    for arm in ARMS:
        windows = [r for r in samples if r["work"] == "fixed" and r["build"] == arm]
        require([r["period"] for r in windows] == [0, 1, 2], "fixed order")
        for r in windows:
            require((r["served"], r["refused"], r["steady_min"], r["steady_max"]) == (48, 8, 2, 2),
                    "fixed volume")
            require(type(r["server_cpu_ns"]) is int and r["server_cpu_ns"] > 0, "server clock")
        rows[arm] = [r["server_cpu_ns"] for r in windows]
    return tuple(rows.values())


def sensitivity(guard, stage):
    require(len(guard) == len(stage) == 3, "three CPU pairs")
    deltas = [s - g for g, s in zip(guard, stage, strict=True)]
    total = sum(deltas)
    reduced = [total - d for d in deltas]
    return total, all(v > 0 for v in reduced), all(v < 0 for v in reduced)


def prove(costs_by_run):
    args, expected = [], []
    for ordinary, staged in costs_by_run.values():
        args.append(",".join(map(str, ordinary + staged)))
        expected.append(" ".join(map(str, sensitivity(ordinary, staged))).lower())
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Cost.lean"]
    lines = subprocess.check_output([*command, *args], text=True, timeout=90).splitlines()
    require(lines == expected and lines, "CPU sensitivity")


def verify(path):
    hashes = pins()
    controls.check(controls.HERE / "controls", hashes)
    orders, rows, fixed_cpu = [], [], {}
    for reverse, name in ((False, "first"), (True, "review")):
        folder = path / name
        observations = iter(paired.records(path / f"{name}-bands.jsonl"))
        blocks = {}
        for mode in MODES[::-1] if reverse else MODES:
            order = paired.load(folder / mode)
            flags = paired.records(folder / f"{mode}.jsonl")
            with patch.object(paired, "ARMS", ARMS), patch.object(paired, "PINS", hashes):
                block = paired.block(order, flags, mode, reverse)
            bands.project(block, order[2], observations)
            fixed_cpu[name, mode] = costs(order[1])
            blocks[mode] = block
            orders.append(order)
        require(next(observations, None) is None, "extra worker observation")
        rows.extend(paired.outcomes(name, reverse, paired.records(folder / "order.jsonl"), blocks))
    paired.gate.cold.prove(orders)
    paired.gate.quiet.prove(orders)
    bands.prove(rows)
    prove(fixed_cpu)
    return rows, paired.project(rows), fixed_cpu


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    results, pairs, cpu = verify(parser.parse_args().folder)
    for key, (guard, stage) in cpu.items():
        print("FIXED", *key, "ms/upload", *(round(sum(group)/24e6, 3) for group in (guard, stage)),
              "delta_ns, always higher, always lower", *sensitivity(guard, stage))
    for key, values in pairs.items():
        print("BALANCE", *key, *values)
    print(*results[0])
    for row in results:
        print(*row.values())
    misses = sum(map(paired.failed, results))
    print(misses, "of", len(results), "starts missed")
    raise SystemExit(int(misses > 0))
