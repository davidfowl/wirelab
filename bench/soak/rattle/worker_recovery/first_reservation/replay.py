"""Replay all three builds per schedule and policy. Never select only the best order or cut."""
import argparse
from itertools import combinations
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..fixed_phases import replay as phases
from ..report import require
from ..stage_pages import replay as stages
from ..worker_spans import replay as spans
from . import controls
from .capture import ARMS, HERE, pins

prove_pairs = stages.prove


def triples(cpu):
    pairs = {}
    for key, group in cpu.items():
        require(len(group) == len(ARMS), "CPU arm count")
        for (a, x), (b, y) in combinations(zip(ARMS, group, strict=True), 2):
            pairs[key, a, b] = x, y
    return pairs


def prove(cpu):
    prove_pairs(triples(cpu))


def regions(root, schedule, name, reverse, stream, index, rows):
    bands = iter(spans.records(root / f"{name}-bands.jsonl"))
    for mode in stages.MODES[::-1] if reverse else stages.MODES:
        quiet = iter(spans.records(root / name / mode / "quiet.jsonl"))
        for build in ARMS[::-1] if reverse else ARMS:
            samples = []
            for number in range(3):
                sample, band, cut = next(stream, None), next(bands, None), next(quiet, None)
                require(sample and band and cut and (cut["build"], cut["period"]) ==
                        (build, number), "region sample identity")
                samples.append(spans.part(sample, band, cut, index))
                index += 1
            rows[name, schedule, mode, build] = samples
        require(next(quiet, None) is None, "extra quiet samples")
    require(next(bands, None) is None, "extra bands")
    return index


def project(path):
    rows, points = {}, []
    for name in ("first", "review"):
        reverse = name == "review"
        stream = iter(spans.records(path / f"{name}-regions.jsonl"))
        index = 0
        for schedule in (("split", "joint") if reverse else ("joint", "split")):
            index = regions(path / schedule, schedule, name, reverse, stream, index, rows)
        require(index == 36 and next(stream, None) is None, "region coverage")
    for key, group in rows.items():
        base = group[0]
        for row in group[1:]:
            points.append((base["quiet"], row["quiet"], base["frames"], row["frames"]))
        print("regions", *key, *(k + "=" + ",".join(str(r[k]) for r in group) for k in base),
              "gap", *(spans.gap(*p) for p in points[-2:]))
    command = ["lean", "-DwarningAsError=true", "--run", spans.HERE / "Regions.lean"]
    args = [",".join(map(str, p)) for p in points]
    output = subprocess.check_output([*command, *args], text=True, timeout=90)
    require(len(points) == 48 and list(map(int, output.splitlines())) ==
            [spans.gap(*p) for p in points], "residual bounds")


def verify(path, traces):
    losses = controls.check(traces, pins())
    misses = 0
    with (patch.object(stages, "ARMS", ARMS), patch.object(stages, "pins", pins),
          patch.object(stages, "prove", prove),
          patch.object(stages.paired.gate.cold, "PLAN", {"fixed": phases.PLAN})):
        for schedule in ("joint", "split"):
            root = path / schedule
            rows, _, full = stages.verify(root)
            heads = phases.split(root, rows) if schedule == "split" else {}
            for label, costs in (("full", full), ("uploads", heads)):
                for (key, a, b), pair in triples(costs).items():
                    print(schedule, *key, label, a, b, "ms/upload", *(round(sum(t)/24e6, 3) for t in pair),
                          "delta_ns, always higher, always lower", *stages.sensitivity(*pair))
            require(len(rows) == 12, "start count")
            for row in rows:
                failed = stages.paired.failed(row) or row.get("cut_over", False)
                misses += int(failed)
                print(schedule, *(row[k] for k in ("series", "mode", "build", "quiet_series",
                      "high", "ceiling", "driver_ns", "queued_ns", "server_ns", "active_rate")),
                      row.get("cut_peak"), row.get("first_pages"), "MISS" if failed else "PASS")
    project(path)
    print(misses, "of 24 starts missed")
    return int(misses > 0 or bool(losses))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--controls", type=Path, default=HERE / "controls")
    args = parser.parse_args()
    raise SystemExit(verify(args.folder, args.controls))
