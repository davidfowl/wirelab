"""Check matched GC graphs while connected and after disconnect."""
import json
from pathlib import Path
import re

from bench.deployment.heap.sustained.split.live.report import check as check_graph
from bench.deployment.run import SIZE
from bench.scale.active.run import WAVES
from bench.scale.run import SPARE
from bench.scale.idle.report import require

PINS = ("61ffac6521701d9669f0f4e87447c24becb31a83", "5a9b73d4cc4ed82d0ca948988bfe04c4dd8fe756")


def schedule(ready=False):
    for batch, order in enumerate((PINS, PINS[::-1]), 1):
        for phase in (("ready",) if ready else ("open", "closed")):
            for pin in order:
                yield batch, phase, pin


def read(root=Path(__file__).parent):
    return [json.loads(line) for name in ("graphs.jsonl", "ready.jsonl", "owners.jsonl")
            for line in (root / name).read_text().splitlines()]


def check(rows):
    expected = [*schedule(), *schedule(True), (1, "open", PINS[1]), (1, "closed", PINS[1])]
    require([(r["batch"], r["phase"], r["pin"]) for r in rows] == expected, "order")
    ids = {}
    for i, row in enumerate(rows):
        require(("owners" in row) == (i >= len(rows) - 2), "missing ownership check")
        pin = row["pin"]
        for field in ("library", "app", "client", "config"):
            key = field, pin if field in ("library", "app") else None
            value = row[field]
            require(re.fullmatch("[0-9a-f]{64}", value) and ids.setdefault(key, value) == value,
                    "build identity")
        check_graph(row)
        phase = row["phase"]
        require(row.get("checked", 0) == (0 if phase == "ready" else SIZE * WAVES), "checked GETs")
        pss = {"ready_kib", "collected_kib"}
        if phase != "ready":
            pss.add("open_kib")
        if phase == "closed":
            pss.add("closed_kib")
        require({k for k in row if k.endswith("_kib")} == pss and
                all(type(row[k]) is int and row[k] > 0 for k in pss), "phase PSS")
        groups = row["groups"]
        require(groups.get("wire", {}).get("Count", 0) == (SIZE if phase == "open" else 0),
                "wrong connection count")
        require(groups["slots"]["Count"] == SIZE + SPARE, "slot limit")
        if "owners" in row:
            o = row["owners"]
            require(all(type(v) is int and v >= 0 for v in o.values()), "owner counter")
            require(o["wires"] == groups.get("wire", {}).get("Count", 0), "heap disagreement")
            require(o["sockets"] - o["disposed"] == o["wires"] + 1, "socket disposal")
            accounted = sum(o[k] for k in ("inputs", "outputs", "splitLines", "pooled", "other"))
            require(accounted == o["buffers"] == groups.get("arrays8216", {}).get("Count", 0),
                    "array accounting")
            require(o["receiveInputs"] <= o["inputs"] <= o["wires"], "receive references")
    require(len({ids["library", pin] for pin in PINS}) == len(PINS), "identical libraries")


def total(row, key):
    return row["groups"].get(key, {}).get("Bytes", 0)


def report(rows):
    check(rows)
    for r in rows[-2:]:
        print(r["phase"], r["owners"])
    for phase in ("ready", "open", "closed"):
        ordered = sorted((r for r in rows[:-2] if r["phase"] == phase),
                         key=lambda r: (r["batch"], PINS.index(r["pin"])))
        print(phase, "previous current previous current")
        for key in sorted({k for r in ordered for k in r["groups"]}):
            print(key, *(total(r, key) for r in ordered))
        print("total bytes", *(r["bytes"] for r in ordered))
        print("96 B continuation count", *(r["continuations"].get("96", 0) for r in ordered))
        print("PSS KiB before collection", *(r[phase + "_kib"] for r in ordered))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=Path(__file__).parent)
    report(read(parser.parse_args().root))
