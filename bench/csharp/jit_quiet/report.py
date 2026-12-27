"""Compare complete diagnostic windows. No optional stopping or filtering."""
import argparse
import json
from pathlib import Path
import subprocess

from bench.csharp.early_tier import report as timing
from bench.csharp.early_tier.run import digest, pins
from bench.csharp.jit_repeat import dispatch
from bench.csharp.jit_repeat.report import spread
from bench.scale.kestrel.dated.report import positive, require

HERE = Path(__file__).resolve().parent
COUNTERS = ("methods", "il", "ticks")
ALL = COUNTERS + ("local",)


def load(path):
    return list(map(json.loads, path.read_text().splitlines()))


def quiet(w):
    return all(w["first"][k] == w["last"][k] for k in COUNTERS)


def check(sample, prior=None):
    require(all(positive(sample[k]) for k in ALL) and sample["local"] <= sample["methods"], "counter")
    require(positive(sample["before"]) and positive(sample["after"]) and
            sample["before"] < sample["after"], "bracket")
    if prior:
        require(sample["before"] > prior["after"], "order")
        require(all(sample[k] >= prior[k] for k in ALL), "regression")


def validate(rows, rebuilt=None):
    if rebuilt:
        ids, hook = pins(rebuilt[0]), digest(rebuilt[1])
    else:
        previous = HERE.parent / "jit_repeat"
        ids = timing.validate(load(previous / "trials.jsonl"))
        for row, arm in zip(load(previous / "dispatch.jsonl"), timing.ARMS, strict=True):
            dispatch.validate(row, arm, ids)
        hook = "77fe84d8dce4d5aad7de1528d3994347779642d5b8e62f80f16e0e84ea1ec711"
    require(len(rows) == len(timing.ORDER) and all(len(r["windows"]) == 4 for r in rows), "schedule")
    require(all(r["hook"] == hook for r in rows), "hook")
    require(all("DOTNET_TieredCompilation" not in r for r in rows), "unexpected tier override")
    # Reuse all §655 checks on both halves, including lifetime CPU.
    halves = []
    for start in (0, 2):
        half = [dict(r, windows=r["windows"][start:start + 2],
                     startup_ns=r["windows"][1]["lifetime_ns"] if start else r["startup_ns"])
                for r in rows]
        require(timing.validate(half) == ids, "library or host identities")
        halves.append(half)
    seen = set()
    for r in rows:
        previous = None
        for index, w in enumerate(r["windows"]):
            first, last = w["first"], w["last"]
            check(first, previous)
            check(last, first)
            if index == 2:
                require(first["before"] - previous["after"] >= 10**9, "idle")
            require(last["before"] - first["after"] >= w["wall_ns"], "coverage")
            for name in ("client", "server"):
                side = w[name]
                require(side["groups_ns"].keys() == side["wait_ns"].keys() == side["slices"].keys(),
                        "scheduling groups")
            key = w["server"]["cpu_ns"], w["client"]["cpu_ns"], w["wall_ns"]
            require(key not in seen, "duplicate")
            seen.add(key)
            previous = last
        check(r["control"], previous)
        require(all(r["control"][k] > previous[k] for k in ("methods", "il", "local")), "positive control")
    return halves


def verify(source, cases):
    args = [",".join(map(str, fields)) for fields, _ in cases]
    result = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", source, *args],
                                     text=True, timeout=90)
    require(result.splitlines() == [str(out).lower() for _, out in cases], "Lean decisions")


def check_single(rows, single, rebuilt=None):
    require(len(single) == 1, "single stock control")
    row = single[0].copy()
    require(row.pop("DOTNET_TieredCompilation", None) == "0", "missing tier override")
    # Reuse the workload and identity checks for the first stock slot.
    # Discard this validation-only grouping. It never reaches compare().
    validate([row, *rows[1:]], rebuilt)
    return row["windows"]


def report(rows, single, rebuilt=None):
    halves = validate(rows, rebuilt)
    print("arm, JIT deltas (methods, IL bytes, ticks, local methods), quiet, server CPU, server wait,"
          " client CPU, client wait (µs/GET), p99 ms, peak PSS KiB")
    checks = []
    for r in rows:
        for w in r["windows"]:
            values = [w[s][k] for s in ("first", "last") for k in COUNTERS]
            checks.append((values, quiet(w)))
            ns = [v for side in ("server", "client") for v in
                  (w[side]["cpu_ns"], sum(w[side]["wait_ns"].values()))]
            print(r["arm"], [w["last"][k] - w["first"][k] for k in ALL], quiet(w),
                  [round(n / timing.COUNT / 1000, 2) for n in ns],
                  round(w["p99_us"] / 1000, 2), max(w["pss_kib"]))
        print("control", [r["control"][k] - r["windows"][-1]["last"][k] for k in ALL])
    extra = check_single(rows, single, rebuilt)
    print("single-tier method deltas", [w["last"]["methods"] - w["first"]["methods"] for w in extra],
          "quiet", [quiet(w) for w in extra])
    for w in extra:
        checks.append(([w[s][k] for s in ("first", "last") for k in COUNTERS], quiet(w)))
    verify(HERE / "Quiet.lean", checks)
    cpu = []
    for half in halves:
        for index, (stock, early, passed) in enumerate(timing.compare(half)):
            cpu.append((early + stock, passed))
            settled = all(quiet(r["windows"][index]) for r in half) if index < 2 else "n/a"
            print(("first", "later", "cumulative")[index], "paired CPU %",
                  [round(100 * (b / a - 1), 2) for a, b in zip(stock, early)],
                  "gate", passed, "all quiet", settled)
        spread(half)
    verify(timing.RULE, cpu)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path, default=HERE / "trials.jsonl")
    parser.add_argument("--rebuilt", type=Path, nargs=2, metavar=("WATCH", "HOOK"))
    args = parser.parse_args()
    report(load(args.path), load(args.path.with_name("single.jsonl")), args.rebuilt)
