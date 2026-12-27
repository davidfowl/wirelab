"""Check the cold schedule and apply its median and control-spread decisions."""
import argparse
import json
from pathlib import Path
import re

from statistics import median

from ..cold.replay import check_listener, compare
from ..placement import direction
from .capture import order

MARKS = ("Accepted", "Opening", "Opened", "Session")
FILES = {"Cold.dll", "Http11.dll"}


def checked(rows):
    seen = set()
    pins = None
    for point, row in zip(order(), rows, strict=True):
        alt, pos, reader, mode, queued, trial = point
        if tuple(row["point"]) != point or any(type(x) is not type(y) for x, y in zip(row["point"], point)):
            raise ValueError("wrong launch order")
        if row["mode"] != mode or row["prep"] is not None:
            raise ValueError("wrong host mode")
        if row["Watched"] is not (mode != "portable") or row["Prepared"] is not (mode == "early"):
            raise ValueError("wrong front transport or preparation")
        if pins is None:
            pins = row["hashes"]
            if set(pins) != FILES or not all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values()):
                raise ValueError("invalid hashes")
        if row["hashes"] != pins:
            raise ValueError("build changed")
        t = row["target"]
        check_listener({k: v for k, v in t.items() if k not in MARKS}, queued)
        stamps = tuple(t[k] for k in ("start", *MARKS, "front"))
        if any(type(v) is not int for v in stamps) or tuple(sorted(stamps)) != stamps:
            raise ValueError("front slot clock order")
        if stamps in seen:
            raise ValueError("duplicate launch")
        seen.add(stamps)
        m = {k: row[k] for k in ("client", "cpu", "allocated", "rss", "peak")}
        if any(type(v) is not int or v <= 0 for v in m.values()) or m["rss"] > m["peak"]:
            raise ValueError("process totals")
        cpu, wait, bracket = row["reader"]
        # Scheduling can delay entry to recv past the handler stamp.
        if (any(type(v) is not int or v < 0 for v in row["reader"]) or
                not 0 < bracket <= t["sent"] - t["armed"]):
            raise ValueError("reader interval")
        m.update(offer=t["offer"], total=t["reply"], wait=t["reply"] - t["send"],
                 reply=t["reply"] - t["start"], front=t["front"] - t["start"],
                 last=t["last"] - t["start"], accepted=t["Accepted"] - t["start"],
                 setup=t["Session"] - t["Accepted"], watch=t["Opened"] - t["Opening"],
                 handler=t["front"] - t["Session"], read_cpu=cpu, runnable=wait,
                 bracket=bracket, excess=max(0, cpu + wait - bracket))
        # compare calls its single candidate "prepare" and its two controls
        # "direct". Never pool the default controls across comparisons.
        arm = "direct" if mode == "default" else "prepare"
        yield alt, (pos, reader, arm, queued, trial), m


def joint(rows):
    """Do the same five-launch batches improve on all three clocks?"""
    if len(rows) != 90:
        raise ValueError("expected six complete triples")
    for start in range(0, 90, 15):
        def lower(key):
            groups = [(rows[j][0][2], median(m[key] for _, m in rows[j:j+5]))
                      for j in range(start, start+15, 5)]
            x, = [v for mode, v in groups if mode == "prepare"]
            a, b = [v for mode, v in groups if mode == "direct"]
            return direction(x, a, b) == "later"
        yield all(lower(key) for key in ("wait", "total", "last"))


def report(rows):
    samples = list(checked(rows))
    print("alternative queue reader metric default_median p95 candidate_median p95 lower higher unclear")
    for alt in ("portable", "early"):
        block = [(p, m) for a, p, m in samples if a == alt]
        for queue in (1, 128):
            for reader in ("overlap", "separate"):
                for metric in block[0][1]:
                    default, candidate, counts = compare(block, queue, reader, metric)
                    print(alt, queue, reader, metric, *default, *candidate, *counts)
                group = [(p, m) for p, m in block if p[1] == reader and p[3] == queue]
                print(alt, queue, reader, "joint improvements", sum(joint(group)))
    print("reader accounting over bracket", sum(bool(m["excess"]) for _, _, m in samples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("launch.jsonl"))
    with parser.parse_args().path.open() as stream:
        report(map(json.loads, stream))
