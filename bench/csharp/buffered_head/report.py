"""Check the controls, whole-window gates and strict interior samples separately."""
import sys
from pathlib import Path

from bench.csharp.early_tier import report as timing
from bench.csharp.jit_quiet import report as outer
from bench.csharp.jit_repeat import dispatch
from bench.csharp.jit_repeat.report import spread
from bench.csharp.jit_window import report as inner
from .check import HERE, check, load, require
from .interior import inside, progress


def validate(rows, held, fixtures, hook=None):
    ids = rows[0]["ids"]
    for arm, probe, split in zip(timing.ARMS, held, fixtures, strict=True):
        dispatch.validate(probe, arm, ids)
        require(probe["check"] == split["check"] and ids[arm] == split["library"], "checker")
    halves = []
    for start in (0, 2):
        half = [dict(r, windows=r["windows"][start:start + 2],
                     startup_ns=r["windows"][1]["lifetime_ns"] if start else r["startup_ns"])
                for r in rows]
        timing.validate(half)
        halves.append(half)
    seen = set()
    for row in rows:
        require(row["driver"] == inner.DRIVER and row["hook"] == (hook or inner.reference()["hook"]) and
                len(row["windows"]) == 4, "instrumentation")
        prior = None
        for i, w in enumerate(row["windows"]):
            if i == 2:
                require(w["first"]["before"] - prior["after"] >= 10**9, "pause")
            for label in inner.PHASES:
                outer.check(w[label], prior)
                prior = w[label]
            for subject in ("server", "client"):
                c = w[subject]
                require(c["groups_ns"].keys() == c["wait_ns"].keys() == c["slices"].keys(), "scheduling")
            key = w["server"]["cpu_ns"], w["client"]["cpu_ns"], w["wall_ns"]
            require(key not in seen, "duplicate")
            seen.add(key)
            require(len(w["points"]) + 2 == len(w["pss_kib"]), "PSS polls")
            progress(w)
        outer.check(row["control"], prior)
        require(all(row["control"][k] > prior[k] for k in ("methods", "il", "local")), "forced call")
    return halves


def report(folder, hook=None):
    rows = load(folder / "trials.jsonl")
    halves = validate(rows, load(folder / "held.jsonl"), check(folder), hook)
    samples, brackets, decisions = [], [], []
    print("arm, server CPU/wait and client CPU/wait µs per GET, p99 ms, peak sampled KiB,"
          " methods, quiet, strict interior (ns)")
    for row in rows:
        for w in row["windows"]:
            for point in w["points"]:
                fields = [w["span"], w["wall_ns"], point["before"], point["after"]]
                samples.append((fields, inside(w["span"], w["wall_ns"], point)))
            fields = [w[s][k] for s in ("go", "done") for k in outer.COUNTERS]
            brackets.append((fields, inner.quiet(w)))
            ns = [v for side in ("server", "client") for v in
                  (w[side]["cpu_ns"], sum(w[side]["wait_ns"].values()))]
            print(row["arm"], [round(n / timing.COUNT / 1000, 2) for n in ns],
                  round(w["p99_us"] / 1000, 2), max(w["pss_kib"]), inner.phases(w, "methods")[1],
                  inner.quiet(w), progress(w))
    outer.verify(HERE / "Interior.lean", samples)
    outer.verify(outer.HERE / "Quiet.lean", brackets)
    for half in halves:
        for i, (stock, direct, passed) in enumerate(timing.compare(half)):
            decisions.append((direct + stock, passed))
            quiet = all(inner.quiet(r["windows"][i]) for r in half) if i < 2 else "n/a"
            print(("first", "later", "cumulative")[i], "paired CPU %",
                  [round(100 * (b / a - 1), 2) for a, b in zip(stock, direct)], "gate", passed, "quiet", quiet)
        spread(half)
    outer.verify(timing.RULE, decisions)


if __name__ == "__main__":
    from .build import digest
    report(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE,
           digest(Path(sys.argv[2])) if len(sys.argv) > 2 else None)
