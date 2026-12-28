"""Keep the configuration experiment separate from the late collection run."""
from copy import deepcopy
from pathlib import Path
import sys
from statistics import median
from unittest.mock import patch

from ...conserve import report as gates
from ...first_fill.writer.reconnect.idle import report as paired
from ..report import check_pins, require, turnover
from . import config, run

HERE = Path(__file__).parent


def check(pins, rows, live=None):
    check_pins(pins, live)
    observed = deepcopy(rows)
    defaults = set()
    for row, (_, _, arm) in zip(observed, run.schedule(), strict=True):
        require(row["server"] == arm, "arm order")
        if arm.endswith("-probe"):
            config.check(row["config"], arm == "limit-probe")
            if arm == "stock-probe":
                defaults.add(row["config"]["GCHeapHardLimit"])
            # The historical checker expects only the conserve setting.
            row["config"] = {"GCConserveMem": row["config"]["GCConserveMem"]}
    require(len(defaults) == 1, "changing default heap limit")
    # Both settings use the exact same ordinary and diagnostic files.
    turnover.validate(observed, run.schedule(),
                      {**pins, "limit/Store": pins["stock/Store"], "limit/Probe": pins["stock/Probe"]})


def scheduled_change(rows, count):
    values = {(r["batch"], r["server"]): r["cycles"][-1]["scheduled_us"][1]
              for r in rows if r["groups"] == count}
    triples = [[values[i, arm] for arm in run.ARMS] for i in range(1, 7)]
    # These per-launch percentiles have already been rounded to 0.01 µs.
    changes = [100 * (2 * b / (a + c) - 1) for a, b, c in triples]
    return round(median(changes), 2), sum(b > max(a, c) for a, b, c in triples)


def report(folder):
    pins, rows = turnover.base.read(folder / "trials.jsonl")
    check(pins, rows, folder if folder != HERE else None)
    if folder == HERE:
        earlier, _ = turnover.base.read(HERE.parent / "trials.jsonl")
        require(all(earlier[k] == v for k, v in pins.items() if k != "stock/Probe")
                and earlier["stock/Probe"] != pins["stock/Probe"], "unexpected change of binaries")
    turnover.verify(rows)
    with patch.object(paired, "ARMS", run.ARMS):
        gates.verify([records for count in run.COUNTS for records in paired.compare(rows, count)])
    for count in run.COUNTS:
        print(count, "groups, paired scheduled p99 change %, worse than both",
              *scheduled_change(rows, count))
    print("groups, arm, late waves by batch, total late, longest streak, throttled periods,",
          "late with short span, inherited lag %, final release p99 ms")
    for count in run.COUNTS:
        for arm in run.ARMS:
            rounds = [r["cycles"] for r in rows if r["groups"] == count and r["server"] == arm]
            late = [turnover.base.paced.delays(group)[0] for group in rounds]
            longest = max(turnover.base.paced.delays(group)[2] for group in rounds)
            periods = sum(c["cgroup"]["nr_throttled"] for group in rounds for c in group)
            _, short, _, inherited = turnover.base.paced.delays(c for group in rounds for c in group)
            release = median(group[-1]["release_us"][1] for group in rounds)
            print(count, arm, late, sum(late), longest, periods, short, inherited, round(release / 1000, 2))
    print("groups, batch, probe, paced bytes/GET, collections before forced GC,",
          "last committed MiB, used MiB after forced GC open / empty")
    for row in rows:
        if row["server"] in run.ARMS:
            continue
        cycles = row["cycles"]
        last = cycles[-1]
        delta = sum(c["end"]["gc"]["allocated"] - c["warm"]["gc"]["allocated"] for c in cycles)
        gc = last["quiet"]["gc"]
        print(row["groups"], row["batch"], row["server"],
              round(delta / sum(c["checked"] for c in cycles), 2),
              gc["collections"], round(gc["lastCommitted"] / 2**20, 2),
              *(round(last[k]["gc"]["used"] / 2**20, 3) for k in ("collected", "empty_collected")))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
