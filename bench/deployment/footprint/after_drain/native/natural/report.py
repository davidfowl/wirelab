"""Replay identities and collection counts. Fresh runs need not repeat a GC schedule."""
import json
from pathlib import Path
import re
import subprocess
import sys

from . import capture
from .. import indexed
from .... import run
from ....report import require

HERE = Path(__file__).parent
# PUT and 185 groups of four have departed before the retained clients connect.
OLD = 741
HELD = set(range(OLD, OLD + 4))
TOTAL = 1001


def counters(gc, previous=None, forced=False):
    counts = gc["collections"]
    require(all(type(n) is int and n >= 0 for n in
                [gc["allocated"], gc["used"], gc["lastCommitted"], *counts])
            and gc["allocated"] > 0 and gc["used"] > 0 and len(counts) == 3
            and counts[0] >= counts[1] >= counts[2], "GC counts")
    if previous:
        require(gc["allocated"] >= previous["allocated"] and
                all(b >= a + (2 if forced else 0) for a, b in zip(previous["collections"], counts)),
                "missing collection or regressed counter")


def check(row):
    slots = row["slots"]
    visits = row["visits"]
    require(len(visits) == TOTAL and all(type(i) is int and 0 <= i < slots for i in visits), "slot history")
    # Every group completes a wave on all four clients before any may
    # close. The last 64 groups also overlap the retained connections.
    held_slots = set(visits[OLD:OLD + 4])
    for start in range(1, TOTAL, 4):
        group = set(visits[start:start + 4])
        require(len(group) == 4 and (start <= OLD or group.isdisjoint(held_slots)), "concurrent slot reuse")
    previous = row["baseline"]
    counters(previous)
    elapsed, prior = 0, ""
    phases = ["empty", "idle", "open", 1, 4, 16] if row["scans"] == "full" else []
    for point, phase in zip(row["samples"], [*phases, 64, "drained", "forced"], strict=True):
        require(point["phase"] == phase and type(point["phase"]) is type(phase), "phase")
        quiet = phase in ("empty", "idle")
        drained = phase in ("drained", "forced")
        waves = 64 if drained else phase if type(phase) is int else 0
        kept = 0 if quiet else (waves + 1 + int(drained)) * 4
        total = OLD if quiet else OLD + 4 + 4 * waves
        active = set() if quiet or drained else HELD
        require(all(type(point[k]) is int for k in ("warm", "kept", "load", "elapsedNs"))
                and (point["warm"], point["kept"], point["load"]) == (1480, kept, 2048 * waves),
                "GET totals")
        delta = point["elapsedNs"] - elapsed
        require(delta > 0 and (phase != "idle" or delta >= 1_000_000_000)
                and (phase != "drained" or delta >= 250_000_000), "sample interval")
        elapsed = point["elapsedNs"]
        for side in ("before", "after"):
            run.check(point[side], len(active))
        forced = phase == "forced"
        require(point["command"] == ("collect" if forced else "sample"), "collection command")
        counters(point["left"], previous, forced)
        counters(point["right"], point["left"])
        previous = point["right"]

        mask = point["mask"]
        require(type(mask) is str and len(mask) == total and not set(mask) - set("01"), "mask")
        require(all(now <= then for then, now in zip(prior, mask)), "dead target reappeared")
        require(all(mask[i] == "1" for i in active), "missing active target")
        prior = mask


def projection(rows):
    # Deduplicate identical histories across samples. The CLI accepts oldest first.
    keys = dict.fromkeys((r["slots"], tuple(r["visits"][:len(s["mask"])]))
                         for r in rows for s in r["samples"])
    lines = [" ".join(map(str, (slots, *history))) for slots, history in keys]
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", indexed.HERE / "Slots.lean"],
                                     input="\n".join(lines) + "\n", text=True, timeout=120)
    for key, line in zip(keys, result.splitlines(), strict=True):
        predicted = list(map(int, line.split()))
        require(predicted == indexed.latest(key[1]), "Lean and Python disagree")
        keys[key] = set(predicted)
    return keys


def summarize(row, point, predictions):
    mask = point["mask"]
    active = HELD if point["before"]["established"] else set()
    alive = {i for i, flag in enumerate(mask) if flag == "1"} - active
    last = predictions[row["slots"], tuple(row["visits"][:len(mask)])] - active
    model = last if row["arm"] == "stock" else set()
    return (mask[:OLD].count("1"), len(alive), len(last), len(model - alive), len(alive - model))


def load(path, binaries=None, middle=False):
    with path.open() as stream:
        pins = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    with (indexed.HERE / "indexed.jsonl").open() as stream:
        reference = json.loads(next(stream))
    require(pins.keys() == reference.keys() and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())
            and pins == (indexed.pins(binaries) if binaries else reference), "binary identity")
    require(pins["stock/Probe"] != pins["clear/Probe"] and
            pins["stock/weak/Http11.dll"] != pins["clear/weak/Http11.dll"], "identical arms")
    for row, case in zip(rows, capture.schedule(middle), strict=True):
        require(tuple(row[k] for k in ("batch", "slots", "engine", "arm", "scans")) == case
                and type(row["batch"]) is type(row["slots"]) is int, "order")
        check(row)
    return rows


def scan_effect(rows):
    # Compare the same batch, budget, engine and arm at natural drain.
    # The final two observations are always drained and forced.
    pairs = {}
    for r in rows:
        key = r["batch"], r["slots"], r["engine"], r["arm"]
        pairs.setdefault(key, {})[r["scans"]] = r["samples"][-2]
    old = totals = counts = 0
    allocations = []
    for pair in pairs.values():
        a, b = pair["full"], pair["last"]
        old += a["mask"][:OLD] != b["mask"][:OLD]
        totals += a["mask"].count("1") != b["mask"].count("1")
        counts += a["left"]["collections"] != b["left"]["collections"]
        allocations.append(a["left"]["allocated"] - b["left"]["allocated"])
    return len(pairs), old, totals, counts, min(allocations), max(allocations)


def report(rows):
    predictions = projection(rows)
    print("batch slots engine arm scans phase | collections | GC during scan | scan bytes | old disposed last missing extra")
    gets = 0
    for row in rows:
        end = row["samples"][-1]
        gets += sum(end[k] for k in ("warm", "kept", "load"))
        for s in row["samples"]:
            left, right = s["left"], s["right"]
            print(*(row[k] for k in ("batch", "slots", "engine", "arm", "scans")),
                  s["phase"], *left["collections"], left["collections"] != right["collections"],
                  right["allocated"] - left["allocated"], *summarize(row, s, predictions))
    print(len(rows), "launches,", gets, "verified GETs")
    print("pairs, differences in old masks / total survivors / GC counts, min and max extra allocated bytes")
    print(*scan_effect(rows))
    print("surviving targets (range across launches)")
    print("slots arm | old after idle, wave 1, wave 16, drain | total after drain, forced | gen2 by drain")
    for slots in sorted({row["slots"] for row in rows}):
        for arm in ("stock", "clear"):
            series = [{s["phase"]: s for s in r["samples"]} for r in rows
                      if (r["slots"], r["arm"]) == (slots, arm)]
            if not series:
                continue
            ranges = [[points[phase]["mask"][:end].count("1") for points in series if phase in points]
                      for phase, end in (("idle", OLD), (1, OLD), (16, OLD), ("drained", OLD),
                                         ("drained", TOTAL), ("forced", TOTAL))]
            ranges.append([points["drained"]["left"]["collections"][2] for points in series])
            print(slots, arm, *(f"{min(ns)}-{max(ns)}" if ns else "-" for ns in ranges))


if __name__ == "__main__":
    if len(sys.argv) == 1:
        report(load(HERE / "bursts.jsonl"))
        report(load(HERE / "middle.jsonl", middle=True))
    elif len(sys.argv) >= 3 and sys.argv[3:] in ([], ["--middle"]):
        report(load(Path(sys.argv[1]), Path(sys.argv[2]), "--middle" in sys.argv[3:]))
    else:
        raise SystemExit("expected [rows indexed-build-directory [--middle]]")
