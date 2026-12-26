"""Check stop decisions, queue observations and native build coverage together."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from ...load_results import exact_reads
from ...replay import BODY, SECOND, ordered, require
from ..replay import classify, native
from .capture import PLAN


def hashes(values, keys):
    require(values.keys() == keys and all(re.fullmatch("[0-9a-f]{64}", h) for h in values.values()),
            "missing binary identity")


def snapshot(row, key, report):
    """A report sample sits between observed body EOF and the line timestamp."""
    index = int(key) - 1
    line, received = row["lines"][index]
    require(report["line"] == line, "report differs from consumed line")
    first, last = report["before"], report["after"]
    ordered(row["client"][key][1][0], first[0], report["checked"], last[0], received)
    n = report["pending"]
    # From the last newline consumed until the sample there is no other
    # reader. Cross-check completed and not-yet-started WriteLine calls.
    floor = ceiling = 0
    for text, _ in row["lines"][index:4]:
        writer = row["writers"][int(text[-1]) - 1]
        size = len(text.encode("ascii")) + 1
        if writer["printed"] < first[0]:
            floor += size
        if writer["printing"] <= report["checked"]:
            ceiling += size
    # The host joins all reports before printing its stop line.
    if max(w["printed"] for w in row["writers"]) <= report["checked"]:
        ceiling += len(row["lines"][4][0]) + 1
    require(type(n) is int and floor <= n <= ceiling, "impossible pipe count")
    return n >= len(line.encode("ascii")) + 1


def schedules(row):
    complete = {key for key, read in row["reads"].items()
                if key != "1" and read["bytes"] == BODY}
    require(row["reports"].keys() == complete, "missing or extra pipe sample")
    require(row["client"].keys() == row["reads"].keys() - {"1"}, "wrong reader set")
    samples = []
    queued = {}
    for key, (a, b) in sorted(row["client"].items()):
        body = row["reads"][key]
        ordered(body["resume"], a[0], body["first"], body["last"], body["eof"], b[0])
        samples.extend((a, b))
        if key in complete:
            report = row["reports"][key]
            queued[key] = snapshot(row, key, report)
            samples.extend((report["before"], report["after"]))
    ordered(row["begin"], *(s[0] for s in samples), row["end"])
    for i in (1, 2):
        counts = [s[i] for s in samples]
        require(all(type(c) is int and c >= 0 for c in counts) and counts == sorted(counts),
                "scheduler counter reversed")
    # /proc can charge CPU across a short sample boundary. Bound the
    # two charges together over the surrounding stop, as in placement.
    require(sum(samples[-1][i] - samples[0][i] for i in (1, 2)) <= row["end"] - row["begin"],
            "impossible scheduler charges")
    return queued


def replay(records):
    *rows, summary = records
    compilers = {"blood", "rattle"}
    require(summary["exits"] == dict.fromkeys(compilers, 0) and summary["ticks"] > 0,
            "build did not finish")
    hashes(summary["outputs"], compilers)
    hashes(summary["binaries"], {"checks", "library"})
    cpus = rows[0]["cpus"]
    require(len(cpus) == 2 and 0 <= cpus[0] < cpus[1], "CPU pair")
    plan = [(phase, client) for phase, clients in PLAN.items() for client in clients]
    require(len(rows) == len(plan), "incomplete series")
    previous = 0
    results = []
    loaded = []
    for row, (phase, client) in zip(rows, plan, strict=True):
        require(row["phase"] == phase and row["cpus"] == cpus, "wrong phase or CPUs")
        require(row["binaries"] == summary["binaries"], "changed probe")
        masks = dict(client=[cpus[client]], server=[cpus[1-client]])
        if phase == "during":
            masks.update(dict.fromkeys(compilers, [cpus[0]]))
            loaded.append(row)
        else:
            require(row["before"] == row["after"] == {} and
                    all(r["before"] == r["after"] == {} for k, r in row["portable"].items() if k != "1"),
                    "build in control")
        require(row["masks"] == masks, "wrong affinity")
        require(previous < row["begin"] and row["hold"] == "none" and "third" in row, "trial order or gate")
        previous = row["end"]
        ordered(row["begin"], row["start"], row["lines"][-1][1], row["end"])
        outcome = classify(row)
        if phase != "during" and outcome == "passed":
            exact_reads(dict(row, traced=True), row["start"], [
                (row["verdict"]["stop_ms"], row["lines"][4][1], row["reads"]["1"]["resume"])])
        results.append((outcome, schedules(row)))
    native(loaded, len(PLAN["during"]), third=True)
    return results


def describe(rows, results):
    def ms(t):
        return round(t / 1e6, 3)

    for i, (result, queued) in enumerate(results):
        r = rows[i]
        origin = round(r["portable"]["2"]["origin"] * SECOND)
        print(i, r["phase"], "client", r["masks"]["client"][0], result)
        for key, (a, b) in sorted(r["client"].items()):
            writer = r["writers"][int(key)-1]
            print(key, "body queue", ms(b[2]-a[2]), "transport", ms(writer["transport"]-origin),
                  "task observed", ms(writer["observed"]-origin), "EOF", ms(r["reads"][key]["eof"]-origin))
            if key in queued:
                report = r["reports"][key]
                first, last = report["before"], report["after"]
                print("before sample", ms(first[0]-b[0]), "gap wait", ms(first[2]-b[2]),
                      "pending", report["pending"], "queued", queued[key],
                      "report window", ms(last[0]-first[0]), "wait", ms(last[2]-first[2]),
                      "after snapshot", ms(last[0]-report["checked"]))
    print(dict(Counter(outcome for outcome, _ in results)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    rows = list(map(json.loads, parser.parse_args().archive.read_text().splitlines()))
    describe(rows, replay(rows))
