"""Bracket the frozen C# application's traffic with external allocation counters."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import resource
import subprocess
from threading import Event
from time import monotonic_ns

from .. import continuous, demand, proxied, recovery, replay, resources, trial
from . import allocation, queueing, receipt


def counter(path, identity, digest):
    """Two short EventPipe sessions leave the timed workload free of event collection."""
    pid = identity["pid"]
    if proxied.origin_identity(pid) != identity or sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("changed origin or allocation observer")
    began = monotonic_ns()
    data = subprocess.check_output(["dotnet", path, str(pid)], timeout=15)
    ended = monotonic_ns()
    row = json.loads(data)
    if demand.count(row, "pid") != pid or proxied.origin_identity(pid) != identity:
        raise ValueError("allocation reading belongs to another process")
    return dict(began_ns=began, ended_ns=ended, allocated=demand.count(row, "allocated"), pid=pid)


def preflight(path):
    if resource.getrlimit(resource.RLIMIT_NOFILE) != (512, 512):
        raise ValueError("run the C# observer with prlimit --nofile=512:512")
    return sha256(path.read_bytes()).hexdigest()


@contextmanager
def observe(identity, port, target):
    """Take the last sample immediately after recovery, before decoding driver turns."""
    pid = identity["pid"]
    rows = target["samples"] = [queueing.reading(pid, port, check_backlog=True)]
    finished = Event()

    def watch():
        while not finished.wait(.4):
            rows.append(queueing.reading(pid, port))
        rows.append(queueing.reading(pid, port, check_backlog=True))

    with ThreadPoolExecutor(max_workers=1) as worker:
        task = worker.submit(watch)
        try:
            yield finished.set
        finally:
            finished.set()
            task.result()


def score(plan, offers, summary):
    record = summary["application"]
    identity = summary["origin_identity"]
    if plan["server"] != "C#" or record["identity"] != identity or record["counter_sha256"] != plan["counter_sha256"]:
        raise ValueError("changed application or observer")
    if not re.fullmatch("[0-9a-f]{64}", plan["counter_sha256"]):
        raise ValueError("invalid observer hash")
    before, after = record["before"], record["after"]
    samples = record["samples"]
    if not samples:
        raise ValueError("no queue observations")
    for point in before, after:
        if (demand.count(point, "pid") != identity["pid"]
                or demand.count(point, "began_ns") > demand.count(point, "ended_ns")):
            raise ValueError("changed PID or reversed allocation sample")
    # Recovery times include the handoff plus the full uncertainty and drift margin.
    started = receipt.recovery_start(plan)
    observed = summary["recovery"]
    end = started + demand.count(observed, "expired_ns" if "expired_ns" in observed else "observed_ns")
    if not (before["ended_ns"] <= samples[0]["began_ns"] <= samples[0]["ended_ns"]
            < plan["origin_start_ns"] - plan["uncertainty_ns"]
            < end <= samples[-1]["began_ns"] <= samples[-1]["ended_ns"] <= after["began_ns"]):
        raise ValueError("samples do not cover startup through recovery")
    if samples[0]["sockets"] != observed["baseline"]["sockets"]:
        raise ValueError("different socket baselines")
    costs = allocation.score(offers, summary, before["allocated"], after["allocated"],
                             stress=plan.get("stress", False))
    queues = queueing.score(samples, observed["baseline"]["listener"])
    misses = costs["misses"] + queues["misses"]
    if samples[-1]["ended_ns"] > started + offers["seconds"] * replay.SECOND + recovery.LIMIT_NS:
        misses.append("final queue sample missed recovery deadline")
    result = dict(allocation=costs, queues=queues, misses=misses)
    if plan.get("local_resources", False) != ("closing" in record):
        raise ValueError("missing or unexpected local resource reading")
    if "closing" in record:
        closing = record["closing"]
        resources.validate(closing, None, sampled_rss=trial.sampled_rss(plan))
        if (closing["began_ns"] < after["ended_ns"] or closing["listener"] != observed["baseline"]["listener"]
                or any(closing["identity"][k] != identity[k] for k in ("pid", "start_ticks", "group_inode"))):
            raise ValueError("early or mismatched closing resource reading")
        if closing["peak_bytes"] > resources.PEAK_BYTES:
            misses.append("post-recovery group memory peak")
        if closing["hwm_kib"] > resources.PLAN_KIB["C#"](0):
            misses.append("post-recovery process RSS high water")
        if "rollup" in closing and closing["rollup"]["rss_kib"] > resources.PLAN_KIB["C#"](0):
            misses.append("post-recovery sampled process RSS")
        result.update(local_resources=True, closing=closing)
    return result


def review(directory):
    """Score just the application limits. The independent archive and CPU join is still required."""
    plan, digest = trial.read_plan(directory / "plan.json")
    path = directory / "traffic.jsonl"
    batch, summary = map(json.loads, path.read_text().splitlines())
    if (batch["plan_sha256"] != digest or summary["plan_sha256"] != digest
            or batch["origin_identity"] != summary["origin_identity"]
            or batch["server"] != "C#" or summary["server"] != "C#"
            or summary["app"] != plan["app"] or batch["offers"]["rate"] != plan["rate"]):
        raise ValueError("different application trial")
    if ("candidate" in plan) == ("control_archive" in plan) or plan.get("split_driver") is not True:
        raise ValueError("missing or ambiguous archive selection")
    if "candidate" in plan and summary.get("candidate") != plan["candidate"]:
        raise ValueError("different candidate at drain")
    if any(summary[key] != plan[key] for key in ("nginx", "template")):
        raise ValueError("different proxy inputs")
    receipt.check(plan, summary["opening"])
    receipt.check_tail(batch["offers"], summary["recovery"], summary["opening"])
    result = score(plan, batch["offers"], summary)
    stress = plan.get("stress", False)
    traffic = continuous.score(path, plan["rate"], start_ns=plan["driver_start_ns"], stress=stress)
    return dict(result, control="control_archive" in plan, stress=stress,
                steady_offer_issues=traffic["steady_offer_issues"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        result = review(parser.parse_args().directory)
    except (KeyError, OSError, ValueError, TypeError, AttributeError, IndexError) as error:
        print(json.dumps(dict(incomplete=str(error))))
        raise SystemExit(2)
    print(json.dumps(result, indent=2))
    if result["control"] or result["misses"] or result["steady_offer_issues"]:
        raise SystemExit(1)
    raise SystemExit(3 if result["stress"] or result.get("local_resources") else 0)
