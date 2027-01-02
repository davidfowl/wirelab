"""Observe rollback with a full private replacement queue, separately from paced traffic."""
from argparse import Namespace
import asyncio
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from time import monotonic_ns

from bench.rollout.receipts.reload import standby
from bench.rollout.receipts.replay import require
from bench.soak import paced
from bench.soak.origin import CONNECTIONS, outcomes
from bench.soak.origin.split.queueing import BACKLOG
from bench.soak.run import BUDGET, ask
from evidence.server_build import edge
from evidence.server_build.b9923a21.rollout import run, samples
from . import queue, receipt, rollout, switch

driver = run.driver
MARKS = ("held", "full", "queued", "reload", "helper_exit", "first", "retained",
         "vacancy", "answered", "empty", "fresh", "released", "exited", "stopped")


def trace(step):
    times = [step[key] if key in rollout.MARKS else step["queue"][key] for key in MARKS]
    require(all(type(n) is int and n > 0 for n in times)
            and all(a < b for a, b in zip(times, times[1:])), "queue switch order")
    lines = ['trace "managed rollback at capacity"', '  from scenario 1 seed 0',
             "  observes " + ", ".join(MARKS), "  expect holds"]
    return "\n".join(lines + [f"  {name} {i}" for i, name in enumerate(MARKS)]) + "\n"


def check_counts(report):
    steps = report["switches"]
    ports = list(receipt.GENERATIONS)
    # No steady offers in this experiment. Require exactly the two tagged
    # probes per switch plus the separately counted direct connections.
    empty = dict(attempted=0, failed=0, lanes=[])
    counts = driver.account(report["log"], ports, report["workers"], empty, steps)
    require(counts == [1, 2, 1], "misrouted nginx probe")
    direct = [step["credit_queries"] for step in steps] + [CONNECTIONS + BACKLOG + 1]
    for row, routed, probes in zip(report["outcomes"], counts, direct, strict=True):
        outcomes.validate("C#", row)
        require(type(probes) is int and row["Completed"] == routed + probes == sum(row.values()),
                "incomplete service counters")
    require(all(step["free"] == BUDGET for step in steps) and report["final_free"] == BUDGET,
            "missing final credit")


def measurement_groups(report, *, rc12=False):
    require(report["builds"] == [t.identity() for t in rollout.services(rc12).targets()]
            and report["template"] == sha256(driver.template().encode()).hexdigest(), "wrong inputs")
    switch.check_nginx(report["nginx"], rc12=rc12)
    rollout.handoff(report)
    rollout.check_units(report)
    check_counts(report)
    previous, rollback = report["switches"]
    require(previous["stopped"] < rollback["held"], "overlapping switches")
    port = receipt.GENERATIONS[-1]
    queue.check(rollback, port)
    require(rollback["queue"]["pid"] == report["stopped"][-1], "wrong queued origin")
    groups = [[], [], []]
    points = iter(report["samples"])
    for i, step in enumerate(report["switches"]):
        spans = [("held", step["held"], step["reload"])]
        if i == 1:
            spans.append(("queued", step["queue"]["queued"], step["reload"]))
        spans.extend([("fresh", step["fresh"], step["released"]),
                      ("exited", step["exited"], step["stopped"])])
        for event, begin, end in spans:
            point = next(points, None)
            require(point and (point["event"], point["first"]) == (event, i)
                    and len(point["readings"]) == 2 and begin <= point["begin"] <= point["end"] <= end,
                    "bad overlap")
            for offset, row in enumerate(point["readings"]):
                groups[i + offset].append(row)
    require(next(points, None) is None, "extra samples")
    return groups


def check(report, *, rc12=False):
    for rows in measurement_groups(report, rc12=rc12):
        samples.validate(rows)
    # Reproduce the original reason where possible, but never accept a
    # failed capture even when the recorded measurements would pass.
    require("failure" not in report, "failed capture")
    marks = trace(report["switches"][-1])
    if rc12:
        receipt.check_lifetimes(report)
    return marks


async def exercise(nginx, root, stack, report, *, rc12=False):
    monitor = rollout.services(rc12)(Namespace(groups=[None] * 3, output=root, rss_rollup=False), report)
    report.update(builds=[t.identity() for t in monitor.targets], nginx=edge.fingerprint(nginx),
                  template=sha256(driver.template().encode()).hexdigest())
    async with queue.clients():
        port, old = monitor.start_service(0, report["outcomes"][0])
        proxy = driver.Proxy(root, [driver.free_port(), port], 2)
        proxy.start(nginx, stack)
        for i in range(2):
            port, new = monitor.start_service(i + 1, report["outcomes"][i + 1])
            proxy.origins.append(port)
            step = {}
            report["switches"].append(step)

            async def change(index, now, record):
                async def reload():
                    if index == 1:
                        observe("queued")
                    await switch.change(proxy, index, now, record, rc12=rc12)

                if index == 0:
                    await reload()
                else:
                    await queue.pressure(new.pid, port, now, record, reload)

            def observe(event):
                monitor.record(monotonic_ns, event, i, old, new)

            async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
                await driver.swap(proxy, i, old, monotonic_ns, step, observe,
                                  change=change, shutdown=monitor.shutdown)
            old = new
        report["final_free"] = int(await ask(port, b"/free"))
        await monitor.shutdown(old)
        report.update(log=(root / "attempts.log").read_text(), workers=proxy.state()[0],
                      senders=standby.reload_senders((root / "workers.log").read_text(), proxy.master.pid))
        require(report["nginx"] == edge.fingerprint(nginx), "nginx changed")


def capture(nginx, output, *, rc12=False):
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "requires private loopback")
    report = dict(outcomes=[{}, {}, {}], switches=[], samples=[])
    with (output / "queue.json").open("x") as log:
        try:
            with TemporaryDirectory() as tmp, ExitStack() as stack:
                asyncio.run(exercise(nginx, Path(tmp).resolve(), stack, report, rc12=rc12))
            check(report, rc12=rc12)
        except BaseException as error:
            report["failure"] = type(error).__name__
            raise
        finally:
            print(json.dumps(report, indent=2), file=log)


if __name__ == "__main__":
    args = rollout.arguments(__doc__, "nginx output")
    if args.replay:
        print(check(json.loads(args.replay.read_bytes()), rc12=args.rc12), end="")
    else:
        capture(*args.paths, rc12=args.rc12)
