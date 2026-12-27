"""Replay the post-GC snapshots and the separate counter-free workload."""
from pathlib import Path
from statistics import median
import sys

from ..accepts import heap, timing
from ..accepts.report import measures, trials
from ..report import read, require, validate

HERE = Path(__file__).parent
SLOTS = 1024
CHAIN = ("Fill", "Session", "RunSessionAsync", "Serve", "ConnectionSlot")
EMPTY = dict(count=0, bytes=0)


def check_counts(rows):
    builds = {}
    require(len(rows) == 12, "missing snapshot")
    for row, (batch, label, peers) in zip(rows, heap.order(), strict=True):
        arm = "args" if label == "four" else label
        validate(row)
        require((row["batch"], row["policy"], row["peers"], row["slots"], row["arm"]) ==
                (batch, arm, peers, SLOTS, "jit-probe"), "snapshot order")
        require(builds.setdefault(arm, row["build"]) == row["build"], "changed build")
        groups = row["idle"]["groups"]
        arrays = row["buffers"]
        require(all(g["count"] > 0 and g["bytes"] > 0 for g in groups.values()) and
                sum(g["bytes"] for g in groups.values()) == arrays["managedBytes"], "heap total")
        for k in EMPTY:
            require(sum(arrays[name][k] for name in ("wire", "pool", "other")) ==
                    groups["arrays"][k], "arrays")
            require(sum(row["accepts"][name][k] for name in ("operations", "eventArgs")) ==
                    groups["acceptObjects"][k], "accept objects")
        require(row["idle"]["emptyReads"] == peers == groups.get("wire", EMPTY)["count"], "idle reads")
        # The completed readiness check can leave one stream with no Wire.
        streams = groups.get("streams", EMPTY)
        require(streams["count"] in ((3 * peers,) if peers else (0, 3)) and
                streams["bytes"] == 112 * streams["count"], "stream census")
        require(groups["slots"]["count"] == SLOTS, "slots")
        closures = SLOTS if arm == "base" else 0
        require(groups.get("slotClosures", EMPTY) == dict(count=closures, bytes=40 * closures), "closures")
        for key, size in (("operations", 96), ("eventArgs", 296)):
            queue = row["accepts"][key]
            require(queue["pending"] == SLOTS - peers and queue["pendingBytes"] == size * (SLOTS - peers),
                    "pending accepts")
        frames = {m["Name"]: m for m in row["frames"]}
        require(len(frames) == len(row["frames"]) and set(frames) ==
                set(CHAIN if peers else CHAIN[-1:]), "method coverage")
        for name, caller in zip(CHAIN, (*CHAIN[1:], "outside"), strict=True):
            if name not in frames:
                continue
            frame = frames[name]
            require(frame["Next"] == caller and frame["Size"] > 0 and
                    frame["Count"] == (SLOTS if name == "ConnectionSlot" else peers), "wait chain")
        require(frames["ConnectionSlot"]["Size"] == (128 if arm == "base" else 136), "slot size")
        if peers == 1000:
            require([frames[name]["Size"] for name in CHAIN[:-1]] == [104, 448, 112, 160], "idle sizes")
        require(sum(m["Size"] * m["Count"] for m in frames.values()) <=
                groups["continuations"]["bytes"], "frame total")
    require(builds["base"] != builds["args"], "duplicate builds")


def check_trials(rows):
    # Reuse the exact three-workload checks from the accept experiment.
    # Only the name of the candidate changed. 'four' is also a workload.
    require(all(r["policy"] in ("base", "args", "repeat") for r in rows), "unknown arm")
    trials([dict(r, policy="four") if r["policy"] == "args" else r for r in rows])


def report(folder):
    memory = read(folder / "heap.jsonl")
    timed = read(folder / "timing.jsonl")
    check_counts(memory)
    check_trials(timed)
    for r in memory:
        frames = r["frames"]
        groups = r["idle"]["groups"]
        structural = sum(m["Size"] * m["Count"] for m in frames) + groups.get("slotClosures", EMPTY)["bytes"]
        print(r["batch"], r["policy"], r["peers"], "frames+closures", structural,
              "walked", r["buffers"]["managedBytes"], "GC", r["collected"]["used"],
              "pool 8192", r["buffers"]["pool"]["count8192"])
        if r["peers"] == 1000:
            print({m["Name"]: m["Size"] for m in frames})
    print("medians of server CPU us/GET, PSS MiB, p99 us, GET/s")
    for case in timing.CASES:
        data = {arm: [measures(r) for r in timed if (r["case"], r["policy"]) == (case, arm)]
                for arm in ("base", "args", "repeat")}
        for arm, entries in data.items():
            print(case, arm, *(round(median(col), 2) for col in zip(*entries)))
        for i, name in enumerate(("CPU", "PSS", "p99")):
            pairs = [(a[i], b[i], c[i]) for a, b, c in zip(*data.values(), strict=True)]
            print(name, "below both", sum(y < min(x, z) for x, y, z in pairs),
                  "above both", sum(y > max(x, z) for x, y, z in pairs),
                  "paired %", [round(200 * y / (x + z) - 100, 1) for x, y, z in pairs])


if __name__ == "__main__":
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
