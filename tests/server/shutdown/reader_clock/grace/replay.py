"""Recompute paired grace measurements and check each recorded portable verdict."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

from ..replay import BUDGET, EARLY, GRACE, LATE, MS, SHARED, ordered, require, sample, validate
from .capture import ARMS, diagnostics, order

HERE = Path(__file__).parent
ORDER_ERROR = "host control expected b'complete 1', got b'failed'"


def observe(row):
    """Only compare observations available to every adapter, including the plain one."""
    verdict = row["verdict"]
    error = verdict.get("error")
    if error == "inconclusive: reader setup consumed the deadline separation":
        require(row["stop"] >= row["earliest"] - EARLY
                or row["latest"] + LATE >= row["stop"] + GRACE - EARLY
                or row["draining"] + GRACE + LATE >= row["younger"], "unexplained setup rejection")
        require("restart" not in verdict and all("eof" not in p for p in row["peers"]),
                "continued after setup rejection")
        return None
    if error and not error.startswith(SHARED):
        # Keep the original miss. An earlier failure can prevent a third EOF.
        return None
    names, stamps = zip(*row["reports"])
    expected = ("ready", "reading", "reading", "reading", "draining", "failed",
                "complete 1", "failed", "stopped TimedOut 0")
    require(names == (expected if error else expected + ("ready", "stopped Drained 0")), "host reports")
    ordered(*stamps)
    x, y, z = row["peers"]
    stop, draining = row["stop"], row["draining"]
    earliest, latest, younger = row["earliest"], row["latest"], row["younger"]
    ordered(stamps[0], earliest - BUDGET, *x["sends"][0], stamps[1], latest - BUDGET,
            latest - BUDGET + 1200 * MS, *x["sends"][1], younger - BUDGET,
            *y["sends"][0], stamps[2], *z["sends"][0], stamps[3], stop, stamps[4], draining,
            stamps[5], x["checking"], x["eof"], x["returning"], *y["sends"][1],
            stamps[6], y["checking"], y["eof"], y["returning"], *z["sends"][1],
            stamps[7], z["checking"], z["eof"], z["returning"], stamps[8])
    upper = draining + GRACE
    require(stop < earliest - EARLY and latest + LATE < stop + GRACE - EARLY
            and upper + LATE < younger, "overlapping reader windows")
    ordered(earliest - EARLY, x["returning"], latest + LATE)
    require(z["returning"] >= stop + GRACE - EARLY, "premature grace expiry")
    if error:
        match = re.fullmatch(SHARED + r" exceeded its observation window by (\d+\.\d) ms", error)
        require(match and "restart" not in verdict, "unrecognized failure")
        sample(upper, float(match[1]), max(z["returning"], upper + LATE + 1), row["rejected"])
    else:
        require(verdict["restart"] and "rejected" not in row, "missing restart")
        require(z["returning"] <= upper + LATE, "late third EOF passed")
        sample(stop, verdict["old_failure_ms"], x["returning"], min(latest + LATE, y["sends"][1][0]))
        sample(stop, verdict["stop_ms"], max(stamps[8], stop + GRACE - EARLY),
               min(stop + GRACE + 1000 * MS, stamps[9]))
    return dict(eof=z["eof"] - upper, from_stop=z["eof"] - stop - GRACE,
                draining=draining - stop, report=stamps[7] - upper,
                checking=z["checking"] - stamps[7], read=z["eof"] - z["checking"],
                stopped=stamps[8] - z["eof"])


def report_order(row):
    """Was the unexpected failure a different reader? No third EOF was checked."""
    host = row["host"]
    if not host:
        return "inconclusive"
    names, stamps = zip(*row["reports"])
    require(names == ("ready", "reading", "reading", "reading", "draining", "failed",
                      "failed", "complete 1", "stopped TimedOut 0"), "report order")
    ordered(*stamps)
    a, b, c = host["readers"]
    x, y, z = row["peers"]
    require(host["frequency"] == 1000 * MS and [p["id"] for p in (a, b, c)] == [1, 2, 3],
            "clock or identity")
    require([p["result"] for p in (a, b, c)] == ["failed", "complete 1", "failed"],
            "unexpected reader report")
    for p, i in ((a, 5), (b, 7), (c, 6)):
        ordered(p["observed"], p["printing"], stamps[i])
        ordered(p["printing"], p["printed"], stamps[8])
    require(stamps[5] < c["printing"], "ambiguous first failure")
    ordered(stamps[5], x["eof"], *y["sends"][1], stamps[6], row["rejected"], stamps[7])
    require(len(z["sends"]) == 1 and "eof" not in z and "eof" not in y
            and "restart" not in row["verdict"], "continued after rejection")
    return "report order"


def locate(row):
    """Locate the first late stamp. Do not infer the cause of a notification delay."""
    if row["verdict"].get("error") == ORDER_ERROR:
        return report_order(row)
    host = row["host"]
    if not host or not host.get("detail") or observe(row) is None:
        return "inconclusive"
    validate(row)
    d = host["detail"]
    reader = host["readers"][2]
    peer = row["peers"][2]
    require(d["id"] == reader["id"] == 3, "wrong reader")
    if (d["status"] != "cancelled" or reader["fired"] or not d["registered"]
            or not d["notified"] or not d["cancelled"]):
        return "inconclusive"
    # Token notification can race the pending operation's continuation.
    # It belongs on a separate branch of the trace.
    ordered(host["armed"], d["entered"], host["callback"], d["propagating"])
    if not d["propagating"] <= d["cancelled"] <= d["notified"]:
        return "inconclusive"
    if d["issued"] < peer["sends"][1][0]:
        return "inconclusive"
    ordered(d["issued"], d["registered"])
    if d["registered"] > d["entered"] or d["notified"] < d["propagating"]:
        return "inconclusive"
    steps = [
        ("timer entry", d["entered"]), ("delivery", host["callback"]),
        ("propagation", d["propagating"]), ("read notification", d["notified"]),
        ("resume", d["resuming"]), ("GetResult", d["resumed"]), ("throw", d["finished"]),
        ("catch", reader["observed"]), ("print", reader["printing"]),
        ("report", row["reports"][7][1]), ("EOF", peer["eof"]), ("return", peer["returning"]),
    ]
    ordered(*(t for _, t in steps))
    limit = row["draining"] + GRACE + LATE
    for name, t in steps:
        if t > limit:
            return name
    return "sample" if "error" in row["verdict"] else "pass"


def read(path, diagnostic=False):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    plan = diagnostics() if diagnostic else order()
    require([(r["block"], r["busy"], r["arm"]) for r in rows] == list(plan), "incomplete or reordered matrix")
    observer = {r["cpu"] for r in rows}
    separate = {r["server"] for r in rows if not r["busy"]}
    require(len(observer) == len(separate) == 1 and observer.isdisjoint(separate), "placement changed")
    binaries = {}
    for row in rows:
        arm = row["arm"]
        require((row["cpu"] == row["server"]) == row["busy"], "placement mismatch")
        kind = {"dump": "trace", "hold": "detail"}.get(arm, arm)
        hashes = row["binaries"]
        require(len(hashes) == 2 and all(re.fullmatch("[0-9a-f]{64}", h) for h in hashes), "invalid build")
        require(hashes == binaries.setdefault(kind, hashes), "binary changed within arm")
        require(row["hold"] == "none", "unexpected oldest-reader control")
        observed = observe(row)
        if row["host"]:
            require(arm in ("dump", "detail", "hold"), "unexpected timer dump")
            require(row["host"]["delay_ms"] == 0, "first timer delayed")
            if diagnostic:
                require(row["host"]["detail"]["delay_ms"] == (400 if arm == "hold" else 0), "wrong control")
            if observed is not None:
                validate(row)
        elif arm in ("dump", "detail", "hold"):
            require("error" in row["verdict"], "missing timer dump on success")
    require(len({h[1] for h in binaries.values()}) == len(binaries), "same library in distinct builds")
    return rows


def summarize(rows):
    for busy in (False, True):
        print("Competing" if busy else "Separate")
        blocks = {i: {} for i in range(4)}
        for row in rows:
            if row["busy"] == busy:
                blocks[row["block"]][row["arm"]] = observe(row)
                if "error" in row["verdict"]:
                    print("MISS", row["block"], row["arm"], row["verdict"]["error"])
        for arm in ARMS:
            samples = [b[arm] for b in blocks.values() if b[arm] is not None]
            print(arm, len(samples), "medians ms", {k: round(median(v[k] for v in samples) / MS, 2)
                                                    for k in samples[0]} if samples else {})
        for before, after in [*zip(ARMS, ARMS[1:]), ("plain", "dump")]:
            for metric in ("eof", "stopped"):
                paired = [(b[after][metric] - b[before][metric]) / MS for b in blocks.values()
                          if b[before] is not None and b[after] is not None]
                if paired:
                    print(after, "minus", before, metric, "min/median/max ms",
                          *(round(f(paired), 2) for f in (min, median, max)),
                          "positive", sum(d > 0 for d in paired), "of", len(paired))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("comparison", type=Path, nargs="?", default=HERE / "compare.jsonl")
    parser.add_argument("detail", type=Path, nargs="?", default=HERE / "detail.jsonl")
    args = parser.parse_args()
    summarize(read(args.comparison))
    print("Third reader", Counter((row["arm"], locate(row)) for row in read(args.detail, True)))
