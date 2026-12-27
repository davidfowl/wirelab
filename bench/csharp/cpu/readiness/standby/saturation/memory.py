"""Check an entire process lifetime before reporting bursts or exporting timestamps."""
import argparse
import json
import lzma
from pathlib import Path

from ...mixed.report import p99, split
from ...mixed.trace import export_batch
from .report import EXCHANGES, WINDOW_NS, positive, require, show, validate
from .retention import KEYS, WAVES
from .run import COUNT

PARTS = ("Pss_Anon", "Pss_File", "Pss_Shmem")
FIELDS = {*KEYS, *PARTS, "Rss", "Pss", "Private_Dirty", "threads"}
CUMULATIVE = ("allocated", "gen0", "gen1", "gen2", "methods", "il_bytes")
FINAL = ("drained", "disposed", "collected")


def phase(current, previous=None, collect=False):
    require(current.keys() == FIELDS and all(type(x) is int and x >= 0 for x in current.values()),
            "invalid memory counters")
    require(current["threads"] and current["Rss"] >= current["Pss"] > 0
            and current["Rss"] >= current["Private_Dirty"], "invalid resident sample")
    # Linux reports the three components and their total separately in whole KiB.
    require(0 <= current["Pss"] - sum(current[k] for k in PARTS) <= 2048, "PSS components")
    require(current["gen0"] >= current["gen1"] >= current["gen2"]
            and current["heap"] >= current["fragmented"], "invalid GC sample")
    if previous is not None:
        require(all(current[k] >= previous[k] for k in CUMULATIVE), "counter decreased")
        if collect:
            require(current["gen2"] >= previous["gen2"] + 2, "missing full collections")
    return current


def check(result):
    require(result.keys() == {"mode", "listening", "waves", *FINAL}
            and result["mode"] in ("natural", "forced", "external")
            and len(result["waves"]) == WAVES, "incomplete process")
    previous = phase(result["listening"])
    phases = ("closed", "quiet", "forced") if result["mode"] == "forced" else ("closed", "quiet")
    for wave in result["waves"]:
        require(wave.keys() == {"trial", "observer", *phases}, "wrong phases")
        row = validate(wave["trial"], "eager")
        start = previous["allocated"]
        for key in phases:
            previous = phase(wave[key], previous, key == "forced")
        cost = sum(b["allocated"] for b in row["batches"])
        require(positive(wave["observer"])
                and wave["observer"] + cost <= wave["closed"]["allocated"] - start,
                "allocations exceed process delta")
    for key in FINAL:
        previous = phase(result[key], previous, key == "collected")
    return result


def display(result):
    def line(label, data):
        print(label, "MiB PSS anon file shared managed committed",
              *(round(data[k] / 2**20, 3) for k in ("Pss", *PARTS, "managed", "committed")),
              "GC", *(data[k] for k in ("gen0", "gen1", "gen2")), "threads", data["threads"])

    print(result["mode"])
    line("listening", result["listening"])
    for i, wave in enumerate(result["waves"], 1):
        print("wave", i, "snapshot bytes", wave["observer"])
        show(wave["trial"])
        for key in ("closed", "quiet", "forced"):
            if key in wave:
                line(key, wave[key])
    for key in FINAL:
        line(key, result[key])
    batches = [b for wave in result["waves"] for b in wave["trial"]["batches"]]
    print("measured exchanges", WAVES * EXCHANGES,
          "snapshot bytes", sum(w["observer"] for w in result["waves"]),
          "in-round bytes", sum(b["allocated"] for b in batches),
          "bytes from listening to disposal", result["disposed"]["allocated"] - result["listening"]["allocated"])
    parts = [part for b in batches for part in split(b["stamps"], WINDOW_NS)]
    print("p99 ms backlog dispatch reply total",
          *(round(p99([part[i] for part in parts]) / 1e6, 3) for i in range(4)))
    print("misses", sum(COUNT - b["summary"]["timely"] for b in batches),
          "queued unsent pending",
          *(sum(b["summary"][k] for b in batches) for k in ("queued", "unsent", "pending")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    with (lzma.open if args.file.suffix == ".xz" else open)(args.file, "rt") as stream:
        result = check(json.load(stream))
    if args.trace:
        for wave in result["waves"]:
            for b in wave["trial"]["batches"]:
                export_batch(WINDOW_NS, b["stamps"], b["summary"])
    else:
        display(result)
