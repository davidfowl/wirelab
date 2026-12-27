"""Bind both orders and the handler-only control to matching executable digests."""
import argparse
import json
from pathlib import Path

from ..cold_get import replay as cold
from ..report import require
from .capture import ARMS, order

HERE = Path(__file__).parent


def review(rows, reverse):
    meta, *records = rows
    require(meta["reverse"] is reverse, "wrong order")
    hashes = meta["hashes"]
    require(set(hashes) == {*ARMS, "hold"} and len(set(hashes.values())) == 3 and
            all(len(v) == 64 and bytes.fromhex(v).hex() == v for v in hashes.values()), "build hashes")
    for group, count in zip(meta["leaders"], [1, 64], strict=True):
        require(len(group) == 2 and all(type(x) is int and 0 <= x < count for x in group), "leader")
    trials = []
    for start, ((work, arm), row) in enumerate(zip(order(reverse), records, strict=True)):
        require(all(r["build"] == arm for r in [row["attempt"], *row["samples"]]), "arm")
        # The previous single-build checker has one fixed label. Project the
        # already checked labels only. Its digest must still match this arm.
        record = dict(row, attempt=dict(row["attempt"], build="ordinary"),
                      samples=[dict(r, build="ordinary") for r in row["samples"]])
        result, cuts = cold.check(record, start, work, hashes[arm])
        later = cuts[2:]
        result.update(build=arm, readers=[p["seen"] for p in cuts[1:]],
                      rss_kib=[p["rss"] for p in cuts[1:]],
                      first_faults=sum(p["first"] for p in later),
                      other_faults=sum(p["prior"] + p["idle"] for p in later),
                      max_ms=max(s["slowest_ms"] for s in row["samples"]))
        trials.append(result)
    return hashes, trials


def records(path):
    return list(map(json.loads, path.read_text().splitlines()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    folder = parser.parse_args().folder
    hashes = None
    for reverse, name in enumerate(("first", "review")):
        builds, trials = review(records(folder / f"{name}.jsonl"), bool(reverse))
        require(hashes is None or hashes == builds, "changed binaries")
        hashes = builds
        for trial in trials:
            print(name, trial)
