"""Compare complete triples of fresh processes. Keep both sides of the handover."""
import argparse
from collections import Counter
from itertools import groupby
import json
from math import ceil
from pathlib import Path
import re
from statistics import median

from .run import QUEUES, READERS, TRIALS, order
from ..placement import direction


def check_listener(t, count):
    stamps = "offer armed start returned sent done joined closed".split()
    optional = "send front last reply".split()
    if (set(t) != set(stamps + optional + ["calls"])
            or type(t["calls"]) is not int or t["calls"] != count
            or any(type(t[k]) is not int or t[k] <= 0 for k in stamps + (optional if count else []))
            or (not count and any(t[k] is not None for k in optional))):
        raise ValueError("incomplete listener")

    def ordered(keys):
        values = [t[k] for k in keys.split()]
        if values != sorted(values):
            raise ValueError(f"wrong order for {keys}")

    ordered("offer armed start returned done joined closed")
    # On an empty listener the client can signal done before Listen even runs.
    ordered("armed sent done")
    if count:
        ordered("offer send armed")
        ordered("start front reply sent")
        ordered("front last sent")
        if count == 1 and t["front"] != t["last"]:
            raise ValueError("one request has two handler times")


def checked(rows):
    hashes = None
    seen = set()

    def unique(t, count):
        check_listener(t, count)
        clocks = tuple(sorted(t.items()))
        if clocks in seen:
            raise ValueError("duplicate listener measurement")
        seen.add(clocks)

    for point, row in zip(order(), rows, strict=True):
        _, _, arm, queued, _ = point
        if (tuple(row["point"]) != point or
                any(type(x) is not type(y) for x, y in zip(point, row["point"]))):
            raise ValueError("wrong run order")
        if hashes is None:
            hashes = row["hashes"]
            if (set(hashes) != {"Cold.dll", "Http11.dll"} or
                    not all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes.values())):
                raise ValueError("invalid build identities")
        if row["hashes"] != hashes:
            raise ValueError("build changed")
        resources = ("cpu", "client", "allocated", "rss", "peak")
        if any(type(row[k]) is not int or row[k] <= 0 for k in resources) or row["peak"] < row["rss"]:
            raise ValueError("invalid process totals")
        t = row["target"]
        unique(t, queued)
        if arm == "prepare":
            if row["prep"] is None:
                raise ValueError("missing warmup")
            unique(row["prep"], 1)
            if t["offer"] < row["prep"]["closed"]:
                raise ValueError("warmup still active")
        elif row["prep"] is not None:
            raise ValueError("unexpected warmup")

        metrics = {k: row[k] for k in resources}
        metrics.update(offer=t["offer"], launch=t["returned"] - t["start"], drained=t["joined"])
        if queued:
            metrics.update(front=t["front"] - t["start"], last=t["last"] - t["start"],
                           reply=t["reply"] - t["start"], wait=t["reply"] - t["send"],
                           total=t["reply"], client_done=t["sent"])
        yield point, metrics


def compare(samples, queue, reader, key):
    # One prepared and two direct batches of five fresh processes. Compare
    # medians within each triple before aggregating the six decisions.
    groups = [(p, m[key]) for p, m in samples if p[3] == queue and p[1] == reader]
    batches = []
    direct, prepared = [], []
    for (_, _, arm, _), batch in groupby(groups, key=lambda r: r[0][:4]):
        values = [v for _, v in batch]
        if len(values) != TRIALS:
            raise ValueError("incomplete batch")
        (prepared if arm == "prepare" else direct).extend(values)
        batches.append((arm, median(values)))
    decisions = Counter()
    for i in range(0, len(batches), 3):
        triple = batches[i:i + 3]
        candidate, = [value for arm, value in triple if arm == "prepare"]
        a, b = [value for arm, value in triple if arm == "direct"]
        # The existing direction function names the *direct* side's change.
        decisions[{"later": "lower", "earlier": "higher", "unclear": "unclear"}[
            direction(candidate, a, b)]] += 1

    def summary(values):
        return median(values), sorted(values)[ceil(0.95 * len(values)) - 1]

    return summary(direct), summary(prepared), tuple(decisions[k] for k in ("lower", "higher", "unclear"))


def report(rows):
    samples = list(checked(rows))
    print("queued reader metric | direct median p95 | prepared median p95 | lower higher unclear")
    for q in QUEUES:
        for reader in READERS:
            for key in next(m for p, m in samples if p[3] == q):
                direct, prepared, decisions = compare(samples, q, reader, key)
                unit, scale = ("KiB", 1024) if key in ("allocated", "rss", "peak") else ("ms", 1_000_000)
                print(q, reader, key, unit, *(round(x / scale, 3) for x in direct + prepared), *decisions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    with parser.parse_args().archive.open() as stream:
        report(map(json.loads, stream))
