"""Keep first use, reuse and quiet periods separate for each paired launch."""
import json
import lzma
from pathlib import Path
from statistics import median
import sys

from ..mixed.report import analyze, positive, require
from ..mixed.run import COUNT
from .run import MODES, STAGES, order


def sample(s, workers):
    require(s.keys() == {"started", "threads", "rss", "pss"} and
            type(s["started"]) is int and s["started"] == workers and
            positive(s["threads"], s["rss"], s["pss"]) and s["threads"] > workers,
            "incorrect worker or memory sample")


def read(stream):
    rows = []
    for line, (number, mode, limit) in zip(stream, order(), strict=True):
        r = json.loads(line)
        require(r.keys() == {"round", "mode", "limit", "setup_ns", "warm", "stages"} and
                (r["round"], r["mode"], r["limit"]) == (number, mode, limit) and
                positive(r["round"], r["limit"], r["setup_ns"]), "wrong trial")
        peak = limit if mode == "eager" else 0
        sample(r["warm"], peak)
        for s, (holds, window) in zip(r["stages"], STAGES, strict=True):
            require(s.keys() == {"holds", "cpu_ns", "allocated", "traffic", "sample"}
                    and type(s["holds"]) is int and s["holds"] == holds
                    and positive(s["cpu_ns"], s["allocated"]), "wrong stage")
            peak = max(peak, holds)
            sample(s["sample"], peak)
            s["data"] = analyze(s["traffic"], window)
        rows.append(r)
    return rows


def report(rows):
    print("mode limit setup_ms warm_pss_MiB end_pss_MiB CPU_us/exch alloc_B/exch timely")
    for mode, limit in MODES:
        runs = [r for r in rows if (r["mode"], r["limit"]) == (mode, limit)]
        exchanges = len(STAGES) * (COUNT + 2)
        values = [median(r["setup_ns"] for r in runs) / 1e6,
                  median(r["warm"]["pss"] for r in runs) / 2**20,
                  median(r["stages"][-1]["sample"]["pss"] for r in runs) / 2**20]
        for key, units in (("cpu_ns", 1000), ("allocated", 1)):
            values.append(median(sum(s[key] for s in r["stages"]) for r in runs) / exchanges / units)
        print(mode, limit, *(round(v, 3) for v in values),
              sum(s["data"]["timely"] for r in runs for s in r["stages"]))
        print("  stage workers arm_ms scheduled_p99_ms pss_MiB misses")
        for i in range(len(STAGES)):
            stages = [r["stages"][i] for r in runs]
            print(" ", i + 1, stages[0]["sample"]["started"],
                  round(median(s["traffic"]["armed_ns"] for s in stages) / 1e6, 3),
                  round(median(s["data"]["total"] for s in stages) / 1e6, 3),
                  round(median(s["sample"]["pss"] for s in stages) / 2**20, 3),
                  sum(COUNT - s["data"]["timely"] for s in stages))
    print("limit paired_PSS_KiB_demand_minus_eager for each round after warmup and last stage")
    for limit in (2, 32):
        pairs = [{r["mode"]: r for r in rows if r["limit"] == limit and r["round"] == i}
                 for i in range(1, 5)]
        for label, take in (("warm", lambda r: r["warm"]), ("end", lambda r: r["stages"][-1]["sample"])):
            print(limit, label, *((take(p["demand"])["pss"] - take(p["eager"])["pss"]) // 1024
                                  for p in pairs))


if __name__ == "__main__":
    path = Path(sys.argv[1])
    with (lzma.open if path.suffix == ".xz" else open)(path, "rt") as stream:
        report(read(stream))
