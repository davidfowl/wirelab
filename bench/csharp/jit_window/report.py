"""Replay the phase boundaries independently of the original CPU gates."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess

from bench.csharp.early_tier import report as timing
from bench.csharp.jit_quiet import report as previous
from bench.csharp.jit_repeat.records import HEADER, SESSION, WATCH, FOCUS
from bench.csharp.jit_repeat.report import spread
from bench.scale.kestrel.dated.report import positive, require
from .capture import CLIENT, COUNT, DRIVER, HOST, OPEN, ORDER, identity

HERE = Path(__file__).resolve().parent
PHASES = ("first", "go", "done", "last")


def reference():
    row = previous.load(previous.HERE / "trials.jsonl")[0]
    return {k: row["ids"][k] for k in HOST} | {
        "Http11.dll": row["ids"]["stock"], "hook": row["hook"],
        "client": CLIENT, "driver": DRIVER,
    }


def controls(rows, ids):
    for i, (r, setting) in enumerate(zip(rows, ORDER[:2], strict=True)):
        require((r["index"], r["pgo"], r["ids"]) == (i, setting, ids), "probe identity")
        require(re.fullmatch("[0-9a-f]{64}", r["summary"]), "summary digest")
        w = r["workload"]
        require(w["requests"] == COUNT and w["watch"] >= 2 and
                abs(w["dials"] * 100 - COUNT) <= OPEN * 99, "probe workload")
        first = {}
        for text in r["focus"]:
            match = HEADER.fullmatch(text)
            require(match, "tier record")
            number, name, tier, il, size = match.groups()
            require(name in (SESSION, WATCH) and FOCUS[name] == int(il) and int(size) > 0, "tier identity")
            first[name] = min(first.get(name, (float("inf"),)), (int(number), tier, int(size)))
        expected = "Instrumented Tier0" if setting is None else "Tier0"
        require(first.keys() == {SESSION, WATCH} and all(r[1] == expected for r in first.values()), "tier")


def phases(w, key):
    readings = [w[label][key] for label in PHASES]
    return [b - a for a, b in zip(readings, readings[1:])]


def excess(w):
    start, end = w["go"], w["done"]
    return [end["before"] - start["after"] - w["wall_ns"],
            end["after"] - start["before"] - w["wall_ns"]]


def unaccounted(w):
    server = w["server"]
    groups = server["groups_ns"]
    return max(0, server["cpu_ns"] - sum(n for k, n in groups.items() if k != "jit"))


def quiet(w):
    return previous.quiet({"first": w["go"], "last": w["done"]})


def validate(rows, ids):
    require(len(rows) == 4 and ids["driver"] == DRIVER and ids["client"] == CLIENT, "schedule")
    # The old validator expects two build slots. Here the slots identify
    # configurations, not distinct library files. Check the shared DLL above
    # and in every raw row before creating this in-memory projection.
    arm = {None: "stock", "0": "early"}
    slots = {k: ids[k] for k in HOST}
    for setting, name in arm.items():
        slots[name] = sha256(f'{ids["Http11.dll"]}:TieredPGO={setting}'.encode()).hexdigest()
    seen = set()
    for i, (r, setting) in enumerate(zip(rows, ORDER, strict=True)):
        require(set(r) == {"index", "pgo", "ids", "startup_ns", "windows", "control"} and
                (r["index"], r["pgo"], r["ids"]) == (i, setting, ids), "process identity")
        require(len(r["windows"]) == 4, "windows")
        prior = None
        for j, w in enumerate(r["windows"]):
            if j == 2:
                require(w["first"]["before"] - prior["after"] >= 10**9, "pause")
            for label in PHASES:
                previous.check(w[label], prior)
                prior = w[label]
            require(positive(w["wall_ns"]) and
                    excess(w)[0] >= 0, "clock coverage")
            for name in ("client", "server"):
                c = w[name]
                require(c["groups_ns"].keys() == c["wait_ns"].keys() == c["slices"].keys(), "scheduling")
            key = w["server"]["cpu_ns"], w["client"]["cpu_ns"], w["wall_ns"]
            require(key not in seen, "duplicate")
            seen.add(key)
        previous.check(r["control"], prior)
        require(all(r["control"][k] > prior[k] for k in ("methods", "il", "local")), "positive control")
    halves = []
    for start in (0, 2):
        half = [dict(r, arm=arm[r["pgo"]], ids=slots, client=ids["client"],
                     windows=r["windows"][start:start + 2],
                     startup_ns=r["windows"][1]["lifetime_ns"] if start else r["startup_ns"])
                for r in rows]
        timing.validate(half)
        halves.append(half)
    return halves


def report(folder, ids):
    controls(previous.load(folder / "tiers.jsonl"), ids)
    rows = previous.load(folder / "trials.jsonl")
    halves = validate(rows, ids)
    readings, deltas, checks = [], [], []
    print("setting, methods before/during/after, quiet, local, process CPU and matched wait"
          " server then client µs/GET, p99 ms, sampled peak KiB")
    for r in rows:
        for w in r["windows"]:
            for k in previous.ALL:
                readings.append(",".join(str(w[label][k]) for label in PHASES))
                deltas.append(" ".join(map(str, phases(w, k))))
            groups = w["server"]["groups_ns"]
            cpu = w["server"]["cpu_ns"]
            readings.append(f'{cpu},{sum(groups.values())},{groups.get("jit", 0)}')
            deltas.append(str(unaccounted(w)))
            if quiet(w):
                print("quiet, matched JIT ns, minimum JIT or unassigned CPU ns",
                      groups.get("jit", 0), unaccounted(w))
            bounds = [w[s][k] for s in ("go", "done") for k in ("before", "after")]
            readings.append(",".join(map(str, [*bounds, w["wall_ns"]])))
            deltas.append(" ".join(map(str, excess(w))))
            checks.append(([w[s][k] for s in ("go", "done") for k in previous.COUNTERS], quiet(w)))
            ns = [v for side in ("server", "client") for v in
                  (w[side]["cpu_ns"], sum(w[side]["wait_ns"].values()))]
            print(r["pgo"], phases(w, "methods"), quiet(w), phases(w, "local"),
                  [round(n / COUNT / 1000, 2) for n in ns], round(w["p99_us"] / 1000, 2), max(w["pss_kib"]))
    print("bounds on largest excess over client wall ns",
          max(excess(w)[0] for r in rows for w in r["windows"]),
          max(excess(w)[1] for r in rows for w in r["windows"]))
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Phases.lean",
                                      *readings], text=True, timeout=90)
    require(result.splitlines() == deltas, "Lean phases")
    previous.verify(previous.HERE / "Quiet.lean", checks)
    gates = []
    for half in halves:
        for i, (stock, off, passed) in enumerate(timing.compare(half)):
            gates.append((off + stock, passed))
            settled = all(quiet(r["windows"][i]) for r in half) if i < 2 else "n/a"
            print(("first", "later", "cumulative")[i], "paired CPU %",
                  [round(100 * (b / a - 1), 2) for a, b in zip(stock, off)], "gate", passed, "quiet", settled)
        spread(half)
    previous.verify(timing.RULE, gates)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE)
    parser.add_argument("--rebuilt", type=Path, nargs=3, metavar=("STOCK", "HOOK", "CLIENT"))
    parser.add_argument("--probe", action="store_true", help="check native tier controls only")
    args = parser.parse_args()
    ids = identity(*args.rebuilt) if args.rebuilt else reference()
    if args.probe:
        controls(previous.load(args.folder / "tiers.jsonl"), ids)
    else:
        report(args.folder, ids)
