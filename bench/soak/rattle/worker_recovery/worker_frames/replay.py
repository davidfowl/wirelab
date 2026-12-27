"""Compare stack usage on new and returning workers, preserving all cold verdicts."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..fixed_phases import replay as phases
from ..guarded_residency import replay as bands
from ..report import require
from ..stage_pages import replay as stages
from ..worker_spans import replay as spans
from . import controls, interrupted
from .capture import ARMS, HERE, pins


def classify(samples):
    first, middle, last = samples
    result = []
    for later in (middle, last):
        new = back = quiet = 0
        gained, lost, fresh, returning = bands.delta(first, later)
        for a, b, old, now in zip(first["bands"], later["bands"],
                                  first["tasks"], later["tasks"], strict=True):
            if a is None:
                continue
            require(now[0] >= old[0], "read count regressed")
            if now[0] > old[0]:
                if old[0] == 0:
                    new += 1
                else:
                    back += 1
            else:
                quiet += (b & ~a).bit_count()
        require(gained == fresh + returning + quiet, "unassigned gain")
        result.append([new, fresh, back, returning, quiet, lost])
    return result


def activity(folder):
    gaps = []
    for name in ("first", "review"):
        reverse = name == "review"
        for schedule in ("joint", "split"):
            root = folder / schedule
            masks = iter(spans.records(root / f"{name}-bands.jsonl"))
            for mode in (stages.MODES[::-1] if reverse else stages.MODES):
                _, rows, _ = stages.paired.load(root / name / mode)
                for i, arm in enumerate(ARMS[::-1] if reverse else ARMS):
                    samples = rows[3*i:3*i+3]
                    require([s["build"] for s in samples] == [arm]*3, "activity order")
                    cuts = [next(masks) for _ in samples]
                    result = classify(cuts)
                    if arm == "shared":
                        first = samples[0]["quiet_kib"]
                        for row in samples[1:]:
                            gaps.append((first, row["quiet_kib"]))
                    total = sum(s["served"] for s in samples)
                    rate = total * 1e9 / sum(s["active_ns"] for s in samples)
                    print("activity", name, schedule, mode, arm, *result,
                          "active replies/s", round(rate, 2))
            require(next(masks, None) is None, "extra worker cuts")

    args = [f"{first},{later}" for first, later in gaps]
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Headroom.lean", *args]
    lines = subprocess.check_output(command, text=True, timeout=90).splitlines()
    adjusted = [10 * later + 24 > 11 * first for first, later in gaps]
    require(len(gaps) == 16 and lines == [str(fail).lower() for fail in adjusted], "constant overhead")
    print("shared cuts newly failing if both readings were 24 KiB lower",
          [pair for pair, fails in zip(gaps, adjusted, strict=True)
           if fails and 10 * pair[1] <= 11 * pair[0]])


def verify(path, checks):
    interrupted.check()
    controls.check(checks)
    with patch.object(stages, "ARMS", ARMS), patch.object(stages, "pins", pins):
        status = phases.verify(path)
    spans.project(path)
    activity(path)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    parser.add_argument("--controls", type=Path, default=HERE / "controls")
    args = parser.parse_args()
    raise SystemExit(verify(args.folder, args.controls))
