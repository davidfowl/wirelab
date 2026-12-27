"""Keep the cold verdict. Bound what removing net growth in frame mappings could change."""
import argparse
from pathlib import Path
import subprocess

from ..fixed_phases import replay as prior
from ..report import require
from .capture import HERE, BELOW, PAGES, bands

records = prior.prior.paired.records


def part(sample, band, cut, index):
    require(type(sample["index"]) is int and sample["index"] == index and
            type(sample["ns"]) is int and sample["ns"] > 0, "region order")
    masks, edges = sample["bands"], sample["edges"]
    require(masks == band["bands"] and band["tasks"] == cut["tasks"], "wrong poll bands")
    inside = deep = top = 0
    for mask, edge in zip(masks, edges, strict=True):
        if mask is None:
            require(edge is None, "nonworker pages")
            continue
        require(type(mask) is int and len(edge) == 2 and all(type(n) is int for n in edge)
                and 0 <= edge[0] <= BELOW - bands.BELOW and edge[1] in (0, 1), "edge counts")
        inside += 4 * mask.bit_count()
        deep += 4 * edge[0]
        top += 4 * edge[1]
    nh = cut["groups"]["nh"]
    areas = sample["areas"]
    require(len(areas) == nh["regions"] and areas == sorted(areas), "region count")
    for count, size, rss in areas:
        require(all(type(v) is int for v in (count, size, rss)) and count >= 0 and
                0 < size and 0 <= rss <= size and not (size % 4 or rss % 4) and
                size >= 4 * count * PAGES, "invalid area")
    require([sum(col) for col in zip(*areas, strict=True)] == [64, nh["Size"], nh["Rss"]],
            "map totals")
    frames = sum(rss for count, size, rss in areas if count)
    multiples = sum(rss for count, size, rss in areas if not count and size % 2048 == 0)
    single = [rss for count, size, rss in areas if not count and size == 2048]
    # The group totals and pagemap were read at different times.
    # Keep both discrepancies signed rather than clamping them.
    measured = sum(group["Rss"] for group in cut["groups"].values())
    return dict(quiet=cut["quiet_kib"], frames=frames, band=inside, deep=deep, top=top,
                rest=frames - inside - deep - top, multiples=multiples,
                separate=nh["Rss"] - frames - multiples, other=measured - nh["Rss"],
                skew=cut["quiet_kib"] - measured, count=len(single), max2=max(single, default=0))


def points(path, name, reverse):
    stream = iter(records(path / f"{name}-regions.jsonl"))
    index = 0
    for schedule in (("split", "joint") if reverse else ("joint", "split")):
        root = path / schedule
        samples = iter(records(root / f"{name}-bands.jsonl"))
        for mode in prior.prior.MODES[::-1] if reverse else prior.prior.MODES:
            cuts = records(root / name / mode / "quiet.jsonl")
            for i in range(0, 6, 3):
                rows = []
                for cut in cuts[i:i+3]:
                    sample, band = next(stream, None), next(samples, None)
                    require(sample and band, "missing region sample")
                    rows.append(part(sample, band, cut, index))
                    index += 1
                yield (name, schedule, mode, cuts[i]["build"]), rows
        require(next(samples, None) is None, "extra bands")
    require(index == 24 and next(stream, None) is None, "region coverage")


def gap(first, later, before, after):
    return max(0, later - 11 * first // 10 - max(0, after - before))


def project(path):
    args, expected = [], []
    for name in ("first", "review"):
        for key, rows in points(path, name, name == "review"):
            base = rows[0]
            gaps = []
            for row in rows[1:]:
                point = base["quiet"], row["quiet"], base["frames"], row["frames"]
                args.append(",".join(map(str, point)))
                gaps.append(gap(*point))
            expected.extend(gaps)
            print(*key, *(k + "=" + ",".join(str(r[k]) for r in rows) for k in base), "gap", *gaps)
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Regions.lean"]
    lines = subprocess.check_output([*command, *args], text=True, timeout=90).splitlines()
    require(list(map(int, lines)) == expected and len(lines) == 32, "residual bound")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    path = parser.parse_args().folder
    status = prior.verify(path)
    project(path)
    raise SystemExit(status)
