"""Keep the candidate, nginx and resource observer local. Use stdio for the driver."""
import argparse
import asyncio
from contextlib import contextmanager, ExitStack
import json
from math import ceil
from pathlib import Path
import signal
import subprocess
import sys
from time import get_clock_info, monotonic_ns
from types import SimpleNamespace

from evidence.server_build import trial as archives
from ... import paced, run
from .. import (CONNECTIONS, WORKERS, admission, attempts, capacity, demand, outcomes, proxied,
                recovery, replay, resources, settings, trial)
from . import application, calibration, channel, proxy, receipt

SETUP_NS = 3 * replay.SECOND
CONTROL_SECONDS = 5


@contextmanager
def connection(edge, control):
    if not control:
        # The operator owns the private route and the duplex control stream.
        print(json.dumps(dict(nginx_loopback_port=edge)), file=sys.stderr, flush=True)
        yield sys.stdin.buffer, sys.stdout.buffer
        return
    cmd = [sys.executable, "-B", "-m", "bench.soak.origin.split.driver", str(edge)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            yield child.stdout, child.stdin
            if child.wait(timeout=5):
                raise ValueError("driver exited unsuccessfully")
        finally:
            if child.poll() is None:
                child.kill()


def receive(reader, kind, digest=None, timeout=30):
    def expired(*_):
        raise TimeoutError(f"missing {kind} from driver")

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.alarm(timeout)
        message = channel.read(reader)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    if message.get("kind") != kind or (digest is not None and message.get("plan_sha256") != digest):
        raise ValueError(f"expected {kind} for this plan")
    return message


def prepare(reader, writer, args, expected, path):
    ping = receive(reader, "ping", timeout=120)
    stamp = monotonic_ns()
    channel.send(writer, kind="stamp", stamp_ns=stamp)
    reply = receive(reader, "exchange")
    if demand.count(reply, "send_ns") != demand.count(ping, "send_ns") or demand.count(reply, "stamp_ns") != stamp:
        raise ValueError("mismatched clock exchange")
    exchange = dict(send_ns=ping["send_ns"], stamp_ns=stamp, receive_ns=demand.count(reply, "receive_ns"),
                    drift_ppb=args.drift_ppb, error_ns=args.error_ns)
    plan = dict(expected, rate=args.rate, collect_outcomes=True, split_driver=True,
                **calibration.schedule(exchange, SETUP_NS))
    if args.local_resources:
        plan["local_resources"] = True
        if plan["candidate"]["revision"] == trial.RC12:
            plan["rss_policy"] = trial.RC12_RSS
    if args.stress:
        plan["stress"] = True
    if args.counter:
        plan["counter_sha256"] = args.counter_digest
    trial.check_candidate(plan, expected)
    if args.control:
        plan["control_archive"] = plan.pop("candidate")["archive_sha256"]
    with path.open("x") as file:
        print(json.dumps(plan, sort_keys=True), file=file)
    saved, digest = trial.read_plan(path)
    if saved != plan:
        raise ValueError("changed plan")
    return plan, digest


def drive(reader, writer, plan, digest, opening, seconds, edge, origin, pid, result, stream, finish):
    if monotonic_ns() >= plan["origin_start_ns"] - plan["uncertainty_ns"]:
        raise ValueError("missed opening")
    channel.send(writer, kind="start", plan_sha256=digest, start_ns=plan["driver_start_ns"],
                 rate=plan["rate"], seconds=seconds, **({"stress": True} if plan.get("stress") else {}))
    ready = receive(reader, "ready", digest)
    opening["driver_accepted_ns"] = demand.count(ready, "accepted_ns")
    calibration.check_opening(plan, opening)
    tail = receive(reader, "tail", digest, timeout=seconds + 30)
    opening["driver_tail_ns"] = demand.count(tail, "tail_ns")
    start = opening["recovery_start_ns"] = receipt.recovery_start(plan)
    local = SimpleNamespace(port=edge, peer_type=proxied.Peer, start_ns=start)
    observed = result["recovery"]
    errors = result["errors"]
    incomplete = False
    try:
        asyncio.run(recovery.observe(local, seconds, pid, origin, observed))
    except TimeoutError:
        observed["expired_ns"] = monotonic_ns() - start
        errors.append("recovery deadline expired")
    except (OSError, EOFError, ValueError, asyncio.LimitOverrunError) as error:
        incomplete = True
        errors.append(f"recovery observation failed: {type(error).__name__}")

    if finish:
        finish()
    report = receive(reader, "result", digest)
    row = report["offers"]
    channel.send(stream, server=result["server"], offers=row, plan_sha256=digest,
                 origin_identity=result["origin_identity"])
    errors.extend(report["errors"])
    if row["seconds"] != seconds or row["rate"] != plan["rate"] or row["period"] != 0:
        raise ValueError("driver changed the workload")
    result["timing"] = replay.check(row, start_ns=plan["driver_start_ns"])
    result.update({key: row[key] for key in (*paced.COUNTS, "start_lag_p99_ns", "due_to_check_p99_ns")})
    for key in ("burst_checked", "burst_refused", "cut", "resets"):
        result[key] = demand.count(report, key)
    if sorted(report["completed"]) != sorted(lane["checked"] for lane in row["lanes"]):
        raise ValueError("driver lost a steady lane")
    if not min(report["completed"]):
        errors.append("empty steady lane")
    if incomplete:
        raise ValueError("missing recovery observation")
    opening["origin_tail_ns"] = start + observed["tail_ns"]
    receipt.check_tail(row, observed, opening)
    if reason := recovery.check(observed, row):
        errors.append(reason)
    return row


@contextmanager
def local_observer(observer, counter, record):
    """Retain an unscored allocation reading if the final resource bracket failed."""
    completed = False
    try:
        with observer as opening:
            yield opening
            completed = True
    except Exception:
        if completed:
            # The observer failed on exit. Never supply the scorer's "after"
            # field or let a counter error replace the observer's exception.
            try:
                record["diagnostic_after"] = application.counter(
                    counter, record["identity"], record["counter_sha256"])
            except Exception as error:
                record["diagnostic_error"] = type(error).__name__
        raise


def capture(args, expected, verify, result, stream):
    name = expected["server"]
    group = args.origin_group
    selected = None if args.control else group.stat().st_ino
    seconds = CONTROL_SECONDS if args.control else demand.PERIODS * demand.SECONDS
    totals = {}
    with admission.origin_server(name, WORKERS, run.BUDGET, connections=CONNECTIONS, group=group,
                                 totals=totals) as (origin, pid):
        identity = result["origin_identity"] = proxied.origin_identity(pid)
        if selected is not None and identity["group_inode"] != selected:
            raise ValueError("origin left its resource group")
        if args.counter:
            record = result["application"] = dict(counter_sha256=args.counter_digest, identity=identity)
            record["before"] = application.counter(args.counter, identity, args.counter_digest)
        with proxied.recorded_edge(args.nginx, origin, result) as (edge, _, log), ExitStack() as stack:
            reader, writer = stack.enter_context(connection(edge, args.control or args.local_resources))
            plan, digest = prepare(reader, writer, args, expected, args.output / "plan.json")
            result["plan_sha256"] = digest
            cost = result["proxy_cost"] = dict(before=proxy.snapshot(log.parent))
            baseline = asyncio.run(recovery.baseline(pid, origin))
            result["recovery"] = dict(baseline=baseline)
            finish = None
            if args.counter:
                finish = stack.enter_context(application.observe(identity, origin, record))
            if args.control:
                opening = dict(sample=dict(ended_ns=monotonic_ns()), accepted_ns=monotonic_ns())
            else:
                # observing's local wait and child join use the host clock.
                local = dict(plan, driver_start_ns=plan["origin_start_ns"])
                observer = resources.observing(args.output / "samples.jsonl", identity, local, digest, port=origin)
                if args.local_resources and args.counter:
                    observer = local_observer(observer, args.counter, record)
                opening = stack.enter_context(observer)
                if opening["sample"].get("listener") != baseline["listener"]:
                    raise ValueError("different upstream listener")
            result["opening"] = opening
            if proxied.origin_identity(pid) != identity:
                raise ValueError("origin changed during setup")
            row = drive(reader, writer, plan, digest, opening, seconds, edge, origin, pid, result, stream, finish)
            try:
                asyncio.run(capacity.logged(log, row["attempted"]))
            except TimeoutError:
                result["errors"].append("missing steady log rows")
            cost["after"] = proxy.snapshot(log.parent)
            if args.control:
                print(json.dumps(proxy.score(plan, result)), file=sys.stderr)
        if args.counter:
            record["after"] = application.counter(args.counter, identity, args.counter_digest)
        result["proxy"] = attempts.check_log(result["attempt_log"], origin, row)
        result["free"] = asyncio.run(asyncio.wait_for(recovery.credit(origin), 2))
        if args.local_resources:
            record["closing"] = resources.reading(pid, origin, baseline, rss_rollup=True)
        if proxied.origin_identity(pid) != identity or result["free"] != run.BUDGET:
            raise ValueError("changed origin or outstanding upload credit")
    result.update(drained=True, outcomes=totals)
    outcomes.reconcile(result)
    if verify() != expected:
        raise ValueError("changed candidate")
    if not args.control:
        result["candidate"] = expected["candidate"]


def measure(args):
    expected = archives.selected(args.records, args.archive, args.revision, args.language, args.root,
                                 probe_revision=args.probe_revision)
    name = expected["server"]
    path = args.output / "traffic.jsonl"
    if args.counter:
        args.counter_digest = application.preflight(args.counter)
    args.output.mkdir()
    result = dict(expected, **settings(name), errors=[], drained=False)
    del result["candidate"]
    with archives.staged(expected, args.records, args.archive, args.nginx) as verify, path.open("xb") as stream:
        try:
            capture(args, verify(), verify, result, stream)
        finally:
            stream.write(json.dumps(result).encode() + b"\n")
    extra = None
    if args.counter and args.control:
        plan, _ = trial.read_plan(args.output / "plan.json")
        with path.open() as stream:
            extra = application.score(plan, json.loads(stream.readline())["offers"], result)
        print(json.dumps(extra), file=sys.stderr)
    if args.control:
        print(json.dumps(dict(control=True, server=name, checked=result["checked"], skipped=result["skipped"],
                              errors=result["errors"], drained=result["drained"])), file=sys.stderr)
        return int(bool(result["errors"] or (extra and extra["misses"])))
    report = trial.score(args.output / "plan.json", path, args.output / "samples.jsonl", candidate_inputs=expected)
    with (args.output / "score.json").open("x") as file:
        print(json.dumps(report, indent=2), file=file)
    return trial.status(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("records", "archive", "nginx", "output"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--probe-revision", help="full commit of the separately measured C# writer")
    parser.add_argument("--language", choices=archives.SERVERS, required=True)
    parser.add_argument("--root", choices=archives.ROOTS, required=True)
    tier = parser.add_mutually_exclusive_group(required=True)
    tier.add_argument("--rate", type=int, choices=(demand.TARGET // 2, demand.TARGET))
    tier.add_argument("--stress", action="store_true", help="observe twice the target rate without a release verdict")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--control", action="store_true", help="five seconds on local loopback, never a candidate")
    mode.add_argument("--origin-group", type=Path, help="empty delegated cgroup for a separate driver run")
    parser.add_argument("--local-resources", action="store_true",
                        help="600s C# resource observation with the driver on this VM, ineligible for #9")
    parser.add_argument("--drift-ppb", type=int)
    parser.add_argument("--error-ns", type=int)
    parser.add_argument("--counter", type=Path, help="path to the .NET 11 Counter.dll for C# application limits")
    args = parser.parse_args()
    if args.stress:
        if args.control:
            parser.error("stress requires the full separate-host trial")
        args.rate = demand.STRESS
    if args.counter and args.language != "dotnet":
        parser.error("--counter only applies to C#")
    if not args.control and args.language == "dotnet" and not args.counter:
        parser.error("a separate C# trial needs --counter")
    if args.local_resources:
        if args.control or args.stress or args.language != "dotnet":
            parser.error("--local-resources requires --origin-group and a C# service rate")
        if args.drift_ppb is not None or args.error_ns is not None:
            parser.error("local child inherits the host monotonic clock")
        # One Linux clock has zero relative drift. Keep the existing split
        # protocol's smallest positive upper bound and a full tick of error.
        args.drift_ppb = 1
        args.error_ns = ceil(get_clock_info("monotonic").resolution * replay.SECOND)
    elif args.control:
        args.drift_ppb = args.error_ns = 0  # One system monotonic clock.
    elif not (args.drift_ppb and args.error_ns and min(args.drift_ppb, args.error_ns) > 0):
        parser.error("supply independent positive bounds for both clocks")
    try:
        return measure(args)
    except resources.WrongHost as error:
        print(json.dumps(dict(rejected=str(error))), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, EOFError, subprocess.SubprocessError) as error:
        print(json.dumps(dict(incomplete=str(error))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
