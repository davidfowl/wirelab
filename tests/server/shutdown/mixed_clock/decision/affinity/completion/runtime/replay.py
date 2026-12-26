"""Separate worker clock bounds, scheduler charges and client observations."""
import argparse
from collections import defaultdict
from itertools import combinations
import json
from pathlib import Path
import subprocess

from .. import replay as parent
from ....replay import classify
from ..replay import ordered, require
from .capture import DELAYS, FIELDS, POINTS, SCHEDULER

HERE = Path(__file__).parent


def interval(first, last, start, end, reset, cases):
    duration = end - start
    if first["worker"] != last["worker"]:
        require(not reset, "thread changed inside reset")
        return dict(wall=duration, cpu=None)
    delta = last["cpu"] - first["cpu"]
    charged, wait = (last[k] - first[k] if k in first else None for k in ("charged", "wait"))
    require(0 <= delta <= last["end"] - first["begin"], "impossible CPU interval")
    if reset:
        # Samples surround the reset. Some of their CPU can be outside it.
        pad = start - first["begin"] + last["end"] - end
        bounds = max(0, delta - pad), min(duration, delta)
    else:
        # Samples are inside the check-to-reset gap. Some CPU can be missed.
        pad = first["end"] - start + end - last["begin"]
        bounds = delta, min(duration, delta + pad)
    cases.append(((int(not reset), duration, pad, delta), bounds))
    return dict(wall=duration, cpu=bounds, charged=charged, wait=wait)


def check(row, cases):
    visits = defaultdict(list)
    require(row["runtime"].keys() == {"2", "3"}, "wrong writers")
    results = {}
    detailed = "cpuBegin" in row["runtime"]["2"]["check"]
    fields = set(FIELDS if detailed else FIELDS[:-2])
    mode = row.get("worker_clock", "both")
    require(mode in ("cpu", "both"), "unknown clock")
    if "worker_clock" in row:
        require(detailed, "missing narrow CPU bracket")
    if mode == "cpu":
        fields -= SCHEDULER
    for key in ("2", "3"):
        trace = row["runtime"][key]
        d = row["decision" if key == "2" else "third"]
        t = row["completion"][key]
        require(trace.keys() == set(POINTS), "missing sample")
        cpu = {}
        for name in POINTS:
            s = trace[name]
            require(s.keys() == fields and all(type(v) is int and v >= 0 for v in s.values()),
                    "invalid clock fields")
            if not (d["checked"] if name == "check" else d["passed"]):
                require(not any(s.values()), "sample on skipped path")
                continue
            require(s["worker"] > 0, "missing thread token")
            # Older runs only bounded the combined scheduler and CPU read.
            first, last = s.get("cpuBegin", s["begin"]), s.get("cpuEnd", s["end"])
            ordered(s["begin"], first, last, s["end"])
            cpu[name] = dict(s, begin=first, end=last)
            visits[s["worker"]].append((s, cpu[name]))
        a, b, c = (trace[name] for name in POINTS)
        if d["checked"]:
            ordered(d["checked"], a["begin"], a["end"], t["clearing"])
        if not d["passed"]:
            continue
        start, end = t["resetStart"], t["resetEnd"]
        ordered(a["end"], b["begin"], b["end"], start, end, c["begin"], c["end"], t["clearing"])
        results[key] = (interval(cpu["check"], cpu["before"], d["checked"], start, False, cases),
                        interval(cpu["before"], cpu["after"], start, end, True, cases))
    # Prepare consumed token 1. All subsequent assignments are sampled
    # here, but threads can pause before incrementing the token counter.
    seen = set(visits) | {1}
    require(seen == set(range(1, len(seen) + 1)), "missing thread token")
    for samples in visits.values():
        samples.sort(key=lambda pair: pair[0]["begin"])
        # Adjacent pairs alone could use the same middle bracket twice.
        for (sa, a), (sb, b) in combinations(samples, 2):
            ordered(sa["end"], sb["begin"])
            require(all(a[k] <= b[k] for k in (SCHEDULER & fields) | {"cpu"}),
                    "thread counter reversed")
            require(b["cpu"] - a["cpu"] <= b["end"] - a["begin"], "impossible thread CPU")
    return results


def replay(data, controls=False):
    if controls:
        rows = data
        require([r["delay"] for r in rows] == ["none"] * 5 + list(DELAYS), "control order")
        parent.replay(rows[:5], forced=True)
        for prev, row in zip(rows[4:6], rows[5:], strict=True):
            ordered(prev["lines"][-1][1], row["start"])
            require(row["hold"] == "none" and classify(row) == "passed", "delay control failed")
            parent.check(row)
    else:
        rows = data[:-1]
        require(all("runtime" in r for r in rows), "incomplete worker trace")
        require(all(r["delay"] == "none" for r in rows), "forced native trial")
        parent.replay(data)
    return clocks(rows, controls)


def clocks(rows, controls=False):
    require(len({r.get("worker_clock", "both") for r in rows}) == 1, "mixed clock modes")
    cases = []
    results = [check(row, cases) for row in rows]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Worker.lean",
                                      *(",".join(map(str, args)) for args, _ in cases)],
                                     text=True, timeout=60)
    require(output.splitlines() == [f"{lo} {hi}" for _, (lo, hi) in cases], "Lean CPU bounds")
    if controls:
        sleep, spin = (r["2"][1] for r in results[-2:])
        require(sleep["wall"] >= 20_000_000 and sleep["cpu"][1] < 20_000_000
                <= spin["cpu"][0], "delay controls did not separate CPU")
    return results


def show(rows, results):
    def fmt(part):
        if part["cpu"] is None:
            return f"{part['wall']/1e6:.3f} changed thread"
        return " ".join("-" if n is None else f"{n/1e6:.3f}"
                        for n in (part["wall"], *part["cpu"], part["wait"], part["charged"]))

    print("stop phase writer | before and inside reset (wall, CPU low/high, wait, charge ms) | client wait ms")
    for i, (row, pairs) in enumerate(zip(rows, results), 1):
        if "error" in row["verdict"]:
            print("stop", i, row["verdict"]["error"])
        for key, pair in pairs.items():
            wait = "-"
            if key in row.get("client", {}):
                a, b = row["client"][key]
                wait = f"{(b[2]-a[2])/1e6:.3f}"
            print(i, row.get("phase", row["delay"] if row["hold"] == "none" else row["hold"]),
                  key, fmt(pair[0]), "|", fmt(pair[1]), "|", wait)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    data = list(map(json.loads, args.archive.read_text().splitlines()))
    show(data, replay(data, args.controls))
