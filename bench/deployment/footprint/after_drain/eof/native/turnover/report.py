"""Compare two opposite launch orders at each final wave count."""
from pathlib import Path
import sys

from .. import capture as native
from ..report import factors
from .capture import LENGTHS, PEERS, WAVES, jobs, require, run

HERE = Path(__file__).resolve().parent


def validate(pins, rows):
    native.validate(pins, probe=True)
    for row, job in zip(rows, jobs(), strict=True):
        require("failed" not in row and all(row[k] == v for k, v in job.items()), "launch order")
        require(row["binary"] == pins[run.key(row["arm"], True)], "probe identity")
        require(type(row["quiet_ns"]) is int and row["quiet_ns"] >= run.QUIET_NS, "short quiet period")
        previous = idle = factors.snapshot(row["idle"], 0, 1, True)
        for g, waves in zip(row["groups"], (WAVES, WAVES, row["waves"]), strict=True):
            require(set(g) == {"warm", "checked", "end", "final_checked", "before_close", "drained"}
                    and g["checked"] == waves * PEERS and g["final_checked"] == PEERS, "GET count")
            warm = factors.snapshot(g["warm"], PEERS, 1, True, previous)
            end = factors.snapshot(g["end"], PEERS, 1, True, warm)
            # The reuse barrier samples GC counters only, without another PSS reading.
            before = factors.snapshot(dict(g["end"], gc=g["before_close"]), PEERS, 1, True, end)
            previous = factors.snapshot(g["drained"], 0, 1, True, before)
            require(warm["allocated"] < end["allocated"] < before["allocated"] < previous["allocated"],
                    "counter order around reuse and close")
        empty = factors.snapshot(row["empty"], 0, 1, True, previous)
        factors.snapshot(row["collected"], 0, 1, True, empty, collect=True)
        require(row["config"] == rows[0]["config"], "different collector settings")
        factors.parent.budget.validate_probe(dict(config=row["config"], arm="stock", before=idle, after=empty))


def metrics(row):
    # Final open is before the last reuse GET on each socket. All GC counters
    # are process totals or snapshots, never attributed to individual objects.
    end = row["groups"][-1]["end"]
    gc = end["gc"]
    values = [end["pss"]["Pss"], gc["allocated"], gc["lastCommitted"], gc["collections"][0]]
    for phase in ("empty", "collected"):
        values.extend((row[phase]["pss"]["Pss"], row[phase]["gc"]["used"]))
    values.append(row["empty"]["gc"]["collections"][0] - gc["collections"][0])
    return values


def report(root):
    pins, rows = factors.read(root / "turnover.jsonl")
    reference = (factors.read(HERE.parent / "probe.jsonl")[0] if root == HERE
                 else native.artifacts(root, True))
    require(pins == reference, "different probe or client")
    validate(pins, rows)
    timed = sum(g["checked"] for r in rows for g in r["groups"])
    all_gets = timed + sum(PEERS + g["final_checked"] for r in rows for g in r["groups"])
    print(len(rows), "launches,", timed, "paced GETs,", all_gets, "including warmup and reuse")
    data = {(r["waves"], r["lanes"], r["batch"], r["arm"]): metrics(r) for r in rows}
    print("waves lanes round, skip minus stock. Final open PSS KiB, allocated B, lastCommitted B,",
          "Gen0 count, empty PSS KiB and used B, collected PSS KiB and used B, Gen0 count from open to empty")
    for waves in LENGTHS:
        for lanes in (4, PEERS):
            for batch in (1, 2):
                stock, skip = (data[waves, lanes, batch, a] for a in ("stock", "skip"))
                print(waves, lanes, batch, *(f"{b-a:+d}" for a, b in zip(stock, skip, strict=True)))


if __name__ == "__main__":
    report(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
