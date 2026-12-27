"""Replay policy observations and every cold gate, including the middle reading."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..report import require
from ..shared_idle import replay as cold
from .capture import ARMS, MODES
from . import quiet

HERE = Path(__file__).parent
LAUNCHER = "0dfe1abc9339151409fa0dce7aaa51a609c457e2fc1547e7af21b42d2502b8c7"
PINS = {arm: cold.PINS[arm] for arm in ARMS}


def policy(flags, samples, mode, digest):
    expected = [(row["build"], phase) for row in samples
                for phase in (("start", "quiet") if row["period"] == 0 else ("quiet",))]
    for record, (build, phase) in zip(flags, expected, strict=True):
        require((record["mode"], record["phase"], record["build"]) == (mode, phase, build),
                "launch order")
        require(record["launcher"] == digest, "changed launcher")
        require(record["client"] == 1 and record["listener"] == int(mode == "inherit"),
                "wrong THP policy")


def pages(cut):
    groups = cut["groups"]
    huge = sum(g["AnonHugePages"] for g in groups.values())
    mapped = sum(g["Rss"] for g in groups.values())
    # Advice and actual huge pages are separate observations.
    advised = groups.get("hg", {}).get("Rss", 0)
    return huge, advised, cut["quiet_kib"] - mapped


def verify(order, flags, mode, reverse, pins, launcher):
    attempts, samples, cuts = order
    with patch.object(cold, "ARMS", ARMS):
        results = cold.trials(attempts, samples, cuts, pins, reverse)
    policy(flags, samples, mode, launcher)
    offset = 0
    for result in results:
        n = cold.PLAN[result["work"]][1]
        scans = cuts[offset:offset + n]
        huge, advised, difference = zip(*(pages(cut) for cut in scans), strict=True)
        if mode == "disable":
            require(max(huge) == 0, "THP still resident")
        require(result["needed"] == max(0, result["later"] - 11 * result["first"] // 10),
                "missing cold comparison")
        result.update(policy=mode, levels=[cut["quiet_kib"] for cut in scans],
                      huge=huge, advised=advised, rss_difference=difference)
        offset += n
    return results


def archive(folder):
    orders, results = [], []
    launcher = pins = None
    for reverse, name in enumerate(("first", "review")):
        for mode in MODES[::-1] if reverse else MODES:
            order = cold.load(folder / name / mode)
            flags = cold.records(folder / name / f"{mode}.jsonl")
            if pins is None:
                launcher = flags[0]["launcher"]
                require(len(launcher) == 64 and bytes.fromhex(launcher).hex() == launcher,
                        "launcher digest")
                pins = {r["build"]: r["sha256"] for r in order[0]}
                if folder.resolve() == HERE.resolve():
                    require((launcher, pins) == (LAUNCHER, PINS), "archive identity")
            results.extend(dict(series=name, **row)
                           for row in verify(order, flags, mode, reverse, pins, launcher))
            orders.append(order)
    cold.prove(orders)
    quiet.prove(orders)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = archive(parser.parse_args().folder)
    print(*rows[0])
    for row in rows:
        print(*row.values())
