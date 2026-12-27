"""Retain the original verdicts. Separately bound the effect of fresh band pages."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..ordinary_body import replay as previous
from ..report import require
from . import controls
from .bands import BELOW
from .capture import ARMS, HERE, pins

gate, prior, equal = previous.gate, previous.prior, previous.equal


def validate(sample, cut):
    require(sample["tasks"] == cut["tasks"] and type(sample["ns"]) is int
            and sample["ns"] > 0, "unpaired observation")
    require(type(sample["attempts"]) is int and 1 <= sample["attempts"] <= 4, "attempt count")
    masks = sample["bands"]
    require(len(masks) == len(sample["tasks"]) == 65 and masks.count(None) == 1, "roster")
    require(sample["tasks"][masks.index(None)][0] == 0, "reader outside band roster")
    for bits in masks:
        if bits is not None:
            require(type(bits) is int and 0 < bits < 2**(BELOW + 1) and bits & 1, "invalid mask")
    return masks


def delta(before, after):
    fresh = lost = new = returning = 0
    for a, b, old, now in zip(before["bands"], after["bands"],
                              before["tasks"], after["tasks"], strict=True):
        require((a is None) == (b is None), "worker changed")
        if a is None:
            continue
        extra = (b & ~a).bit_count()
        lost += (a & ~b).bit_count()
        fresh += extra
        if now[0] > old[0]:
            if old[0] == 0:
                new += extra
            else:
                returning += extra
    return fresh, lost, new, returning


def project(rows, cuts, observations):
    stream = iter(cuts)
    for row in rows:
        series = row["quiet_series"]
        points = []
        for i, rss in enumerate(series):
            cut, observation = next(stream, None), next(observations, None)
            require(cut and observation and cut["quiet_kib"] == rss and cut["period"] == i
                    and (cut["work"], cut["build"]) == (row["work"], row["build"]), "quiet order")
            validate(observation, cut)
            points.append(observation)
        changes = [delta(points[0], sample) for sample in points[1:]]
        row["band_pages"] = [sum((b or 0).bit_count() for b in p["bands"]) for p in points]
        row["changes"] = changes
        row["residual_kib"] = [max(0, rss - 11 * series[0] // 10 - 4 * fresh)
                               for rss, (fresh, *_) in zip(series[1:], changes, strict=True)]
    require(next(stream, None) is None, "extra quiet cut")


def prove(rows):
    args, expected = [], []
    for row in rows:
        first, *later = row["quiet_series"]
        for rss, (fresh, *_), left in zip(later, row["changes"], row["residual_kib"], strict=True):
            args.append(f"{first},{rss},{fresh}")
            expected.append(str(left > 0).lower())
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Bands.lean"]
    lines = subprocess.check_output([*command, *args], text=True, timeout=90).splitlines()
    require(lines == expected, "Lean sensitivity")


def verify(root):
    hashes = pins()
    controls.check(root / "controls", hashes)
    results = []
    orders = []
    fixed = gate.quiet.active
    for reverse, series in ((False, "first"), (True, "review")):
        path = root / series
        row, = prior.records(path / "leaders.jsonl")
        with patch.object(gate, "ARMS", ARMS):
            gate.barrier(row, reverse, {k: hashes[k] for k in (*ARMS, "hold")})
        observations = iter(prior.records(path / "bands.jsonl"))
        for plan in ("equal", "cold"):
            with patch.object(previous, "ARMS", ARMS), patch.object(previous, "COLD", ARMS):
                order, rows = previous.block(path / plan, plan, reverse, hashes)
            project(rows, order[2], observations)
            orders.append(order)
            results.extend(dict(series=series, **r) for r in rows)

        require(next(observations, None) is None, "extra observation")

    def active(work):
        return equal.active(work) if work == "equal" else fixed(work)

    gate.cold.prove(orders)
    with patch.object(gate.quiet, "active", active):
        gate.quiet.prove(orders)
        equal.bounded(point for _, _, cuts in orders for point in gate.quiet.points(cuts))
    prove(results)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = verify(parser.parse_args().folder)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(prior.failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
