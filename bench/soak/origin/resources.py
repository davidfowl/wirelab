"""Observe one origin from outside its cgroup. Never starts a server or sends traffic."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import multiprocessing
from pathlib import Path
import time

from ..run import PLAN_KIB
from . import demand, limits, sockets, trial
from .observer import rollup

SECOND = 1_000_000_000
WINDOW = demand.SECONDS * SECOND
# Leave room to complete the read. A late read invalidates the boundary.
LEAD = SECOND // 20
CPU_US = 90_000_000
PEAK_BYTES = 384 << 20
CPU_FIELDS = ("usage_usec", "nr_throttled", "throttled_usec")


class WrongHost(ValueError):
    pass


class ReportedPeakDecrease(ValueError):
    """Only VmHWM fell. Other lifetime counters have separate rejection paths."""


def validate(row, previous, *, sampled_rss=False):
    began = demand.count(row, "began_ns")
    if demand.count(row, "ended_ns") < began:
        raise ValueError("sample clock reversed")
    if previous is not None and began < previous["ended_ns"]:
        raise ValueError("overlapping samples")
    if previous is not None and ("rollup" in previous) != ("rollup" in row):
        raise ValueError("inconsistent page-table RSS coverage")
    if "rollup" in row:
        rollup.measurement(row)
    if sampled_rss and ("rollup" not in row or not row["rollup"]["rss_kib"]):
        raise ValueError("missing page-table RSS")
    drop = hwm_drop(row, previous)
    if drop and not sampled_rss:
        raise ReportedPeakDecrease("lifetime counter decreased")
    return drop


def hwm_drop(row, previous):
    """Validate accounting and return any fall in Linux's reported VmHWM in KiB."""
    problems = limits.issues(row)
    if problems or row["issues"] != []:
        raise WrongHost(", ".join(problems) or "observer rejected host")
    if demand.count(row, "peak_bytes") < demand.count(row, "current_bytes"):
        raise ValueError("current charge above peak")
    if demand.count(row, "hwm_kib") < demand.count(row, "rss_kib"):
        raise ValueError("RSS above high water")
    for key in CPU_FIELDS:
        demand.count(row["cpu"], key)
    if "listener" in row:
        sockets.validate(row["listener"])
    if previous is None:
        return 0
    if row.get("listener") != previous.get("listener"):
        raise ValueError("listener changed during CPU sampling")
    if any(row[key] != previous[key] for key in ("identity", "limits", "ancestors")):
        raise ValueError("origin or limits changed")
    if (any(row["cpu"][k] < previous["cpu"][k] for k in CPU_FIELDS) or
            row["peak_bytes"] < previous["peak_bytes"]):
        raise ValueError("lifetime counter decreased")
    return max(0, previous["hwm_kib"] - row["hwm_kib"])


def schedule(start, uncertainty):
    if type(start) is not int or start <= 0 or type(uncertainty) is not int or not 0 <= uncertainty < WINDOW // 2:
        raise ValueError("invalid origin clock or uncertainty")
    for i in range(demand.PERIODS + 1):
        boundary = start + i * WINDOW
        yield boundary - uncertainty, boundary + uncertainty


def opening(header, baseline, before):
    """Bind the permission to start to the two readings in the resource record."""
    encoded = json.dumps([header, baseline, before], sort_keys=True).encode()
    identity = before["identity"]
    result = dict(sha256=sha256(encoded).hexdigest(), ended_ns=before["ended_ns"],
                  origin={k: identity[k] for k in ("pid", "start_ticks", "group_inode")})
    if "listener" in before:
        result["listener"] = before["listener"]
    return result


def reading(pid, port, previous, *, rss_rollup=False):
    began = time.monotonic_ns()
    if port is not None:
        # Only the idle baseline walks the table. Verify the pinned
        # descriptor on both sides of each timed resource reading.
        listener = (sockets.snapshot(pid, port) if previous is None else previous)["listener"]
        sockets.recheck(pid, listener)
    row = limits.inspect(pid, rss_rollup=True) if rss_rollup else limits.inspect(pid)
    if port is not None:
        sockets.recheck(pid, listener)
        row["listener"] = listener
    row.update(began_ns=began, ended_ns=time.monotonic_ns())
    return row


def capture(path, pid, server, start, uncertainty, *, plan_sha256=None, ready=None, port=None,
            local_resources=False, sampled_rss=False):
    if sampled_rss and (not local_resources or server != "C#" or not plan_sha256):
        raise ValueError("sampled RSS requires a planned local C# observation")
    started = False
    rejected = False

    def wait(until):
        remaining = until - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / SECOND)

    def sample(previous):
        nonlocal rejected
        row = reading(pid, port, previous, rss_rollup=local_resources)
        print(json.dumps(row), file=stream, flush=True)
        if local_resources and "rollup" not in row:
            raise ValueError("missing page-table RSS")
        try:
            validate(row, previous, sampled_rss=sampled_rss)
        except ReportedPeakDecrease:
            # Legacy plans only. After admission the traffic runs to cutoff even if the
            # sampler exits. Keep the remaining diagnostics and fail the
            # capture unconditionally, including when VmHWM recovers.
            if not local_resources or not started:
                raise
            rejected = True
        return row

    boundaries = list(schedule(start, uncertainty))
    with path.open("x") as stream:
        header = dict(server=server, start_ns=start, uncertainty_ns=uncertainty)
        if plan_sha256 is not None:
            header["plan_sha256"] = plan_sha256
        print(json.dumps(header), file=stream, flush=True)
        # Idle baseline before any offers. Reject a shared host immediately.
        previous = sample(None)
        for index, (early, late) in enumerate(boundaries):
            wait(early - LEAD)
            before = sample(previous)
            if before["ended_ns"] > early:
                raise ValueError("missed before sample")
            if index == 0 and ready is not None:
                ready(opening(header, previous, before))
                started = True
            wait(late)
            previous = sample(before)
    if rejected:
        raise ReportedPeakDecrease("lifetime counter decreased")


def observe(path, identity, plan, digest, pipe, port=None):
    """The driver owns this process. It never joins the origin's resource group."""
    with pipe:
        try:
            capture(path, identity["pid"], plan["server"], plan["origin_start_ns"],
                    plan["uncertainty_ns"], plan_sha256=digest, ready=pipe.send, port=port,
                    local_resources=plan.get("local_resources") is True, sampled_rss=trial.sampled_rss(plan))
            pipe.send(dict(complete=True))
        except WrongHost as error:
            pipe.send(dict(rejected=str(error)))
        except (OSError, ValueError, KeyError, TypeError) as error:
            pipe.send(dict(incomplete=type(error).__name__))


def check_opening(sample, identity, accepted, start):
    if "rejected" in sample:
        raise WrongHost(sample["rejected"])
    if (sample.get("origin") != identity or
            type(accepted) is not int or not sample["ended_ns"] <= accepted < start):
        raise ValueError("missing, different or late observer readiness")


@contextmanager
def observing(path, identity, plan, digest, *, port=None):
    """Wait for the opening bracket, never extending the planned start or cutoff."""
    context = multiprocessing.get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    child = context.Process(target=observe, args=(path, identity, plan, digest, writer, port))
    start = plan["driver_start_ns"]
    with reader, writer:
        child.start()
        writer.close()
        try:
            if not reader.poll(max(0, start - time.monotonic_ns()) / SECOND):
                raise ValueError("observer missed the scheduled start")
            first = reader.recv()
            accepted = time.monotonic_ns()
            check_opening(first, identity, accepted, start)
            yield dict(sample=first, accepted_ns=accepted)
            # Recovery can finish before the last sample. Keep the origin
            # alive through the latest boundary and a bounded observer exit.
            last = start + demand.PERIODS * WINDOW + plan["uncertainty_ns"]
            child.join(max(0, last - time.monotonic_ns()) / SECOND + 1)
            if child.exitcode != 0:
                raise ValueError("resource observer did not finish")
            outcome = reader.recv()
            if "rejected" in outcome:
                raise WrongHost(outcome["rejected"])
            if outcome != {"complete": True}:
                raise ValueError("incomplete resource observation")
        finally:
            if child.is_alive():
                child.terminate()
                child.join(1)
            if child.is_alive():
                child.kill()
                child.join()
            child.close()


def score(rows, name, start, uncertainty, *, sampled_rss=False):
    if len(rows) != 1 + 2 * (demand.PERIODS + 1):
        raise ValueError("expected an idle sample and two samples per boundary")
    drops = []
    for i, row in enumerate(rows):
        drop = validate(row, rows[i - 1] if i else None, sampled_rss=sampled_rss)
        if drop:
            drops.append(drop)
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
    # #4. Check every Linux estimate, even when a later one falls.
    # Keep the final raw value separate from the largest reported value.
    maximum = max(row["hwm_kib"] for row in rows)
    if maximum > rss_limit:
        misses.append("process RSS high water")
    if "rollup" in end and any(row["rollup"]["rss_kib"] > rss_limit for row in rows):
        misses.append("sampled process RSS")
    origin = {key: end["identity"][key] for key in ("pid", "start_ticks", "group_inode")}
    result = dict(server=name, start_ns=start, uncertainty_ns=uncertainty, windows=reports,
                  origin_identity=origin, listener=end.get("listener"),
                  peak_bytes=end["peak_bytes"], hwm_kib=end["hwm_kib"], rss_limit_kib=rss_limit,
                  misses=misses, uncertain_windows=uncertain)
    if sampled_rss:
        result.update(hwm_drops_kib=drops, max_hwm_kib=maximum,
                      max_rollup_kib=max(row["rollup"]["rss_kib"] for row in rows))
    return result


def replay(path, server, start, uncertainty, *, plan_sha256=None, exchange=None, sampled_rss=False):
    if sampled_rss and (server != "C#" or not plan_sha256):
        raise ValueError("sampled RSS requires a planned C# observation")
    with path.open() as stream:
        header = json.loads(stream.readline())
        digest = header.pop("plan_sha256", None)
        if plan_sha256 is not None and digest != plan_sha256:
            raise ValueError("resource capture belongs to a different trial")
        if (header != dict(server=server, start_ns=start, uncertainty_ns=uncertainty)
                or type(header["start_ns"]) is not int or type(header["uncertainty_ns"]) is not int):
            raise ValueError("application or schedule changed")
        rows = [json.loads(line) for line in stream]
        result = score(rows, server, start, uncertainty, sampled_rss=sampled_rss)
        if exchange is not None and rows[0]["began_ns"] <= exchange["stamp_ns"]:
            raise ValueError("idle baseline must follow the origin clock stamp")
        if digest is not None:
            result["opening"] = opening(dict(header, plan_sha256=digest), rows[0], rows[1])
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=PLAN_KIB)
    parser.add_argument("record", type=Path)
    parser.add_argument("--start-ns", type=int, required=True, help="scheduled start on this host's monotonic clock")
    parser.add_argument("--uncertainty-ns", type=int, required=True, help="maximum clock alignment error over the trial")
    parser.add_argument("--capture-pid", type=int, help="collect a new record first, otherwise replay only")
    parser.add_argument("--origin-port", type=int, help="IPv4 loopback upstream for a planned capture")
    parser.add_argument("--plan", type=Path, help="bind the capture to a predeclared traffic and CPU schedule")
    args = parser.parse_args()
    if args.capture_pid is not None and args.plan and args.origin_port is None:
        parser.error("planned capture requires --origin-port")
    if args.origin_port is not None and args.capture_pid is None:
        parser.error("--origin-port requires --capture-pid")
    try:
        digest = None
        if args.plan:
            plan, digest = trial.read_plan(args.plan)
            if trial.sampled_rss(plan):
                parser.error("RC12 sampled RSS needs the recovery record. Use evidence.server_build.trial --replay")
            if (args.server, args.start_ns, args.uncertainty_ns) != (
                    plan["server"], plan["origin_start_ns"], plan["uncertainty_ns"]):
                raise ValueError("observer arguments differ from plan")
        if args.capture_pid is not None:
            capture(args.record, args.capture_pid, args.server, args.start_ns, args.uncertainty_ns,
                    plan_sha256=digest, port=args.origin_port)
        result = replay(args.record, args.server, args.start_ns, args.uncertainty_ns, plan_sha256=digest,
                        exchange=plan.get("clock_exchange") if args.plan else None)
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
