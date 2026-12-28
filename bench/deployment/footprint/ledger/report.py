"""Replay the aggregate process readings, without a dump or a running server."""
import argparse
import json
from pathlib import Path
import re

from .capture import ARMS, EXPERIMENTS, schedule

ARCHIVE = Path(__file__).with_name("trials.jsonl")
FILES = ("assemblies", "runtime", "compiler", "files")
NATIVE = ("mainHeap", "arenaShape")
SPLIT = ("stack", "gc", "free", "metadata", "gcMixed")


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def subtotal(groups, keys):
    return sum(groups.get(k, 0) for k in keys)


def validate(row):
    arm = row["arm"]
    load = row["load"]
    check((load["warmup"], load["checked"], load["redials"]) == (150000, 40000, 0), "load")
    check(row["serverGC"] is True and row["heaps"] >= 1 and row["threads"] > 0, "server GC")
    check(row["buffers"]["wire"]["count"] == 0 and row["buffers"]["wires"] >= 1000, "Wire")
    parts = row["parts"]
    check(0 <= row["uncertain"] <= parts["other"], "uncertainty")
    check(set(parts) <= set(FILES + NATIVE + SPLIT + ("other", "codeMaps")), "unknown category")
    check(all(isinstance(n, int) and n >= 0 for n in parts.values()), "negative part")
    previous = None
    for action, sample in zip(ARMS[arm], row["readings"], strict=True):
        check(sample["action"] == action, "action")
        groups = sample["groups"]
        check(all(isinstance(n, int) and n >= 0 for n in groups.values()), "invalid PSS")
        check(abs(sum(groups.values()) - sample["pss"]) <= 128, "rollup drift over 128 KiB")
        check(subtotal(groups, NATIVE) * 1024 <= sample["arenaMapBytes"], "arena size")
        if arm == "oneArena":
            check(sample["arenaMaps"] == 1 and "arenaShape" not in groups, "one arena")
        counters = sample["counters"]
        if arm == "stock":
            check(counters is None, "instrumented stock")
            continue
        command = "sample" if action.startswith("after") else action
        check(counters["action"] == command, "hook action")
        check(counters["serverGC"] == 1 and counters["processors"] == 4, "hook configuration")
        check(counters["arena"] == counters["uordblks"] + counters["fordblks"], "allocator")
        check(counters["trim"] in ((0, 1) if action == "trim" else (-1,)), "trim")
        generations = [counters[f"gen{i}"] for i in range(3)]
        if previous:
            delta = [a - b for a, b in zip(generations, previous)]
            if action == "collect":
                check(min(delta) >= 2, "missing full collections")
            elif action == "trim":
                check(delta == [0, 0, 0], "GC during trim")
        previous = generations
    combined = dict(parts)
    for k in SPLIT:
        combined["other"] += combined.pop(k, 0)
    check(combined == row["readings"][-1]["groups"], "partition")


def read(path):
    expected = (job for name in EXPERIMENTS for job in schedule(name))
    hashes = {}
    with path.open() as stream:
        for line, job in zip(stream, expected, strict=True):
            row = json.loads(line)
            check((row["group"], row["pin"], row["arm"]) == job, "schedule")
            check(set(row["hashes"]) == {"Store.dll", "Store.runtimeconfig.json", "Http11.dll",
                                         "load", "NativeHook.dll", "Reader.dll"}, "files")
            for name, digest in row["hashes"].items():
                key = (row["pin"] if name.startswith(("Store", "Http11")) else "", name)
                check(re.fullmatch("[a-f0-9]{64}", digest) and hashes.setdefault(key, digest) == digest,
                      "binary changed")
            validate(row)
            yield row


def show(rows):
    print("MiB, chronological samples. Final mapping columns partition the last PSS, plus drift.")
    print("pin      run arm          files double stack    GC  libc? other  drift  PSS / glibc in use / estimated managed")
    for row in rows:
        p = row["parts"]
        samples = row["readings"]
        columns = (subtotal(p, FILES), p["codeMaps"], p["stack"], subtotal(p, SPLIT[1:]),
                   subtotal(p, NATIVE), p["other"], samples[-1]["pss"] - sum(p.values()))
        print(row["pin"], f'{row["group"]:3} {row["arm"]:11}', *(f"{n/1024:5.2f}" for n in columns),
              " ".join(f'{s["pss"]/1024:.2f}' for s in samples), end="")
        if samples[0]["counters"]:
            for key in ("uordblks", "used"):
                print(" /", " ".join(f'{s["counters"][key]/2**20:.2f}' for s in samples), end="")
        print()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", nargs="?", type=Path, default=ARCHIVE)
    show(list(read(cli.parse_args().path)))
