"""Observe one origin from outside its cgroup. Never starts a server or sends traffic."""
import argparse
import json
from pathlib import Path
import time

from ..run import PLAN_KIB
from . import demand, limits
from .trial import read_plan

SECOND = 1_000_000_000
WINDOW = demand.SECONDS * SECOND
# Leave room to complete the read. A late read invalidates the boundary.
LEAD = SECOND // 20
CPU_US = 90_000_000
PEAK_BYTES = 384 << 20
CPU_FIELDS = ("usage_usec", "nr_throttled", "throttled_usec")


class WrongHost(ValueError):
    pass


def validate(row, previous):
    began = demand.count(row, "began_ns")
    if demand.count(row, "ended_ns") < began:
        raise ValueError("sample clock reversed")
    problems = limits.issues(row)
    if problems or row["issues"] != []:
        raise WrongHost(", ".join(problems) or "observer rejected host")
    if demand.count(row, "peak_bytes") < demand.count(row, "current_bytes"):
        raise ValueError("current charge above peak")
    if demand.count(row, "hwm_kib") < demand.count(row, "rss_kib"):
        raise ValueError("RSS above high water")
    for key in CPU_FIELDS:
        demand.count(row["cpu"], key)
    if previous is None:
        return
    if began < previous["ended_ns"]:
        raise ValueError("overlapping samples")
    if any(row[key] != previous[key] for key in ("identity", "limits", "ancestors")):
        raise ValueError("origin or limits changed")
    if (any(row["cpu"][k] < previous["cpu"][k] for k in CPU_FIELDS) or
            any(row[k] < previous[k] for k in ("peak_bytes", "hwm_kib"))):
        raise ValueError("lifetime counter decreased")


def schedule(start, uncertainty):
    if type(start) is not int or start <= 0 or type(uncertainty) is not int or not 0 <= uncertainty < WINDOW // 2:
        raise ValueError("invalid origin clock or uncertainty")
    for i in range(demand.PERIODS + 1):
        boundary = start + i * WINDOW
        yield boundary - uncertainty, boundary + uncertainty


def capture(path, pid, server, start, uncertainty, *, plan_sha256=None):
    def wait(until):
        remaining = until - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / SECOND)

    def sample(previous):
        began = time.monotonic_ns()
        row = limits.inspect(pid)
        row.update(began_ns=began, ended_ns=time.monotonic_ns())
        print(json.dumps(row), file=stream, flush=True)
        validate(row, previous)
        return row

    boundaries = list(schedule(start, uncertainty))
    with path.open("x") as stream:
        header = dict(server=server, start_ns=start, uncertainty_ns=uncertainty)
        if plan_sha256 is not None:
            header["plan_sha256"] = plan_sha256
        print(json.dumps(header), file=stream, flush=True)
        # Idle baseline before any offers. Reject a shared host immediately.
        previous = sample(None)
        for early, late in boundaries:
            wait(early - LEAD)
            before = sample(previous)
            if before["ended_ns"] > early:
                raise ValueError("missed before sample")
            wait(late)
            previous = sample(before)


def score(rows, name, start, uncertainty):
    if len(rows) != 1 + 2 * (demand.PERIODS + 1):
        raise ValueError("expected an idle sample and two samples per boundary")
    for i, row in enumerate(rows):
        validate(row, rows[i - 1] if i else None)
    reports, misses, uncertain = [], [], []
    boundaries = list(zip(rows[1::2], rows[2::2], strict=True))
    for i, (early, late) in enumerate(schedule(start, uncertainty)):
        before, after = boundaries[i]
        if before["ended_ns"] > early or after["began_ns"] < late:
            raise ValueError(f"unbracketed boundary {i}")
        if i:
            last_before, last_after = boundaries[i - 1]
            # The inner interval lies wholly inside the window. The outer
            # includes it, even at the extremes of the supplied clock error.
            low = before["cpu"]["usage_usec"] - last_after["cpu"]["usage_usec"]
            upper = {k: after["cpu"][k] - last_before["cpu"][k] for k in CPU_FIELDS}
            reports.append(dict(window=i, lower_usage_usec=low, upper=upper))
            if low > CPU_US:
                misses.append(f"window {i} over CPU budget")
            elif upper["usage_usec"] > CPU_US:
                uncertain.append(i)

    end = rows[-1]
    rss_limit = PLAN_KIB[name](rows[0]["rss_kib"])
    if end["peak_bytes"] > PEAK_BYTES:
        misses.append("group memory peak")
    if end["hwm_kib"] > rss_limit:
        misses.append("process RSS high water")
    origin = {key: end["identity"][key] for key in ("pid", "start_ticks", "group_inode")}
    return dict(server=name, start_ns=start, uncertainty_ns=uncertainty, windows=reports,
                origin_identity=origin,
                peak_bytes=end["peak_bytes"], hwm_kib=end["hwm_kib"], rss_limit_kib=rss_limit,
                misses=misses, uncertain_windows=uncertain)


def replay(path, server, start, uncertainty, *, plan_sha256=None):
    with path.open() as stream:
        header = json.loads(stream.readline())
        digest = header.pop("plan_sha256", None)
        if plan_sha256 is not None and digest != plan_sha256:
            raise ValueError("resource capture belongs to a different trial")
        if (header != dict(server=server, start_ns=start, uncertainty_ns=uncertainty)
                or type(header["start_ns"]) is not int or type(header["uncertainty_ns"]) is not int):
            raise ValueError("application or schedule changed")
        return score([json.loads(line) for line in stream], server, start, uncertainty)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=PLAN_KIB)
    parser.add_argument("record", type=Path)
    parser.add_argument("--start-ns", type=int, required=True, help="scheduled start on this host's monotonic clock")
    parser.add_argument("--uncertainty-ns", type=int, required=True, help="maximum clock alignment error over the trial")
    parser.add_argument("--capture-pid", type=int, help="collect a new record first, otherwise replay only")
    parser.add_argument("--plan", type=Path, help="bind the capture to a predeclared traffic and CPU schedule")
    args = parser.parse_args()
    try:
        digest = None
        if args.plan:
            plan, digest = read_plan(args.plan)
            if (args.server, args.start_ns, args.uncertainty_ns) != (
                    plan["server"], plan["origin_start_ns"], plan["uncertainty_ns"]):
                raise ValueError("observer arguments differ from plan")
        if args.capture_pid is not None:
            capture(args.record, args.capture_pid, args.server, args.start_ns, args.uncertainty_ns, plan_sha256=digest)
        result = replay(args.record, args.server, args.start_ns, args.uncertainty_ns, plan_sha256=digest)
    except WrongHost as error:
        print(json.dumps(dict(rejected=str(error))))
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
        print(json.dumps(dict(incomplete=type(error).__name__)))
        return 2
    print(json.dumps(result))
    return 1 if result["misses"] else 2 if result["uncertain_windows"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
