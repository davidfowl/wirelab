"""Check the paired GET clocks and reconcile the quiet thread observations."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

from .. import replay as held
from ... import run
from ...rattle.worker_recovery.report import read, require
from .capture import BATCHES, ORDER, ROLES

HERE = Path(__file__).parent


def index(rows):
    tasks = defaultdict(dict)
    for r in rows:
        start, period, side, task, role = (r[k] for k in ("start", "period", "side", "task", "role"))
        require(0 <= start < len(ORDER) and 0 <= period < 6 and side in (0, 1), "task sample")
        where = start, period, side
        require(task >= 0 and task not in tasks[where] and 0 <= role < len(ROLES), "task identity")
        tasks[where][task] = ROLES[role]
    return tasks


def census(start, rows, tasks, windows):
    limit = rows[0]["threads"] + run.POOL_THREADS["C#"]
    previous = leader = None
    observations = []
    for i, row in enumerate(rows):
        before, after = (tasks[start["start"], i, side] for side in (0, 1))
        following = windows[3 * i + 3]["trigger"] if i < 5 else start["end_ns"]
        require(windows[3 * i + 2]["done"] <= row["scan_begin"] < row["scan_end"] <= following
                and row["polls"] > 0, "scan outside quiet period")
        # run.quiet sleeps 300 ms before every call to holding. The last
        # wave must finish before any of those waits can start.
        require(row["scan_begin"] - windows[3 * i + 2]["done"] >= row["polls"] * 300_000_000,
                "scan precedes poll waits")
        require(row["stable_scan"] in (0, 1), "scan flag")
        stable = row["stable_scan"] == 1
        if stable:
            require(before == after and len(before) == row["threads"], "task count or class")
            counts = Counter(before.values())
            require(counts["main"] == 1, "main count")
            main = next(k for k, v in before.items() if v == "main")
            if leader is None:
                leader = main
            require(main == leader, "main changed")
        else:
            # Even a rename within one role can invalidate a bracket.
            # The OS thread count remains authoritative.
            counts = Counter(unknown=row["threads"])
        change = None
        if stable and previous is not None:
            change = dict(added=len(before.keys() - previous.keys()),
                          left=len(previous.keys() - before.keys()),
                          renamed=sum(previous[k] != before[k] for k in previous.keys() & before.keys()))
        previous = after if stable else None
        observations.append(dict(total=row["threads"], miss=row["threads"] > limit,
                                 stable=stable, counts=counts, change=change))
    return observations


def grew(rss):
    return max(rss[1:]) > rss[0] * run.GROWTH


def verify(tables, raw_tasks, status):
    require(run.POOL_THREADS["C#"] == 4 and run.GROWTH == 1.1 and run.SLOWEST == 2, "limits")
    order = [("C#", work) for work in ORDER]
    results, lines = held.verify_starts(tables, order, BATCHES)
    tasks = index(raw_tasks)
    failed = False
    for i, result in enumerate(results):
        rows = tables["periods"][6 * i:6 * (i + 1)]
        windows = tables["windows"][18 * i:18 * (i + 1)]
        observations = census(result, rows, tasks, windows)
        rss = [r["quiet_kib"] for r in rows]
        result.update(observations=observations, rss=rss, first=grew(rss[:3]),
                      repeat=grew(rss[3:]), cold=grew(rss))
        failed |= bool(result["misses"] or result["over_plan"] or result["first"] or result["repeat"]
                       or result["cold"] or any(not obs["stable"] for obs in observations))
    require(status == f"{int(failed)}\n", "thread capture status")
    return results, lines


def load(folder):
    tables, status = held.load(folder)
    return tables, list(read(folder, "tasks.csv")), status


def summarize(results):
    for r in results:
        obs = r["observations"]
        print(r["start"], r["work"], "limit", obs[0]["total"] + run.POOL_THREADS["C#"],
              "total", [o["total"] for o in obs], "miss periods", [i + 1 for i, o in enumerate(obs) if o["miss"]])
        print("roles", {key: [o["counts"][key] for o in obs] for key in ROLES})
        print("transitions", [o["change"] for o in obs[1:]])
        print("quiet KiB", r["rss"], "growth misses", [k for k in ("first", "repeat", "cold", "growth") if r[k]])
    groups = [r["observations"] for r in results]
    print("thread misses by period and start", sum(o["miss"] for g in groups for o in g),
          sum(any(o["miss"] for o in g) for g in groups))
    print("first batch thread miss", sum(any(o["miss"] for o in g[:3]) for g in groups),
          "back within allowance at end",
          sum(any(o["miss"] for o in g[:3]) and not g[-1]["miss"] for g in groups))
    print("growth misses", {k: sum(r[k] for r in results) for k in ("first", "repeat", "cold", "growth")})
    if all(o["stable"] for g in groups for o in g):
        print("net counts", {k: sum(g[-1]["counts"][k] - g[0]["counts"][k] for g in groups)
                             for k in ROLES})
    print("slowest GET ms", max(max(r["timed"]) for r in results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=HERE / "runs")
    parser.add_argument("--lean", action="store_true")
    args = parser.parse_args()
    results, lines = verify(*load(args.folder))
    if args.lean:
        held.lean(lines)
        print("Lean checked", len(lines), "waves")
    summarize(results)
