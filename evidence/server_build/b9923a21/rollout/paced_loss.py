"""Run the private two-controller handoff during one steady window per direction."""
import asyncio
import re
from time import monotonic_ns

from bench.rollout.receipts.replay import require
from bench.soak import paced, run
from bench.soak.origin import attempts, demand
from . import pressure, takeover
from .run import driver, RC9, targets

SWITCH = demand.SECONDS * paced.SECOND // 2
# Give each lane two scheduled starts while the old POST is still outstanding.
# Wait a fixed interval, never for a successful reply from the measured clients.
OBSERVE = 2 * run.STEADY * paced.SECOND // demand.TARGET


class PacedLoss(pressure.Pressure):
    async def reload(self, index, now, step):
        await self.request_reload(index, step)
        await self.lose_controller(now, step)
        await asyncio.sleep(OBSERVE / paced.SECOND)
        step["observed"] = now()

    async def exercise(self, row, start):
        def now():
            return monotonic_ns() - start

        traffic = driver.Fresh(self.port, 0, demand.TARGET, None)
        traffic.count = demand.SECONDS * demand.TARGET // run.STEADY
        traffic.rows = [None] * run.STEADY
        traffic.indices = iter(range(run.STEADY))
        traffic.start_ns = start
        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(run.STEADY):
                    group.create_task(traffic.steady(None))
                await asyncio.sleep(max(0, SWITCH - now()) / paced.SECOND)
                async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
                    await driver.swap(self, 0, self.hosts[0], now, row["step"])
        finally:
            row["partial"] = traffic.rows
        row["offers"] = dict(period=0, seconds=demand.SECONDS, rate=demand.TARGET,
                             **paced.summarize(traffic.rows, traffic.count))
        del row["partial"]
        row["free"] = int(await run.ask(self.origins[1], b"/free"))


def routes(row):
    """Check each worker and address before using the single-origin log checker."""
    workers, ports = row["workers"], row["ports"]
    require(len(workers) == len(set(workers)) == 4, "wrong worker set")
    normalized, routed, probes = [], {}, {}
    for line in row["attempts"]:
        pid, tag, fields = line.split(" ", 2)
        if tag in ("-1", "-2"):
            require(tag not in probes, "repeated probe")
            probes[tag] = line
            continue
        generation = workers.index(pid) // 2
        suffix = f" PASSED 127.0.0.1:{ports[generation]} 200 200"
        require(fields.endswith(suffix), "wrong worker, retry or failed response")
        routed[int(tag)] = generation
        normalized.append(f"{tag} {fields.removesuffix(suffix)} PASSED 127.0.0.1:{ports[0]} 200 200\n")
    require(set(probes) == {"-1", "-2"}, "missing probe")
    takeover.check_probes(row, probes["-2"], probes["-1"])
    attempts.check_log("".join(normalized), ports[0], row["offers"])
    return routed


def progress(offers, step, routed):
    # Client decisions, controller events and reply checks share one monotonic clock.
    cutoff = step["takeover"] + OBSERVE
    require(SWITCH <= step["held"] and cutoff <= demand.count(step, "observed") < step["fresh"]
            and step["stopped"] < demand.SECONDS * paced.SECOND, "wrong switch interval")
    for lane in offers["lanes"]:
        before = during = after = False
        for ordinal, outcome, begin, end in lane["turns"]:
            if outcome != "checked":
                continue
            if routed[ordinal] == 0:
                require(begin < step["first"], "old worker served a late start")
                before |= end < step["reload"]
            else:
                require(end > step["reload"], "replacement answered before reload")
                during |= step["takeover"] <= begin and end <= cutoff
                after |= begin > step["stopped"]
        require(before and during and after, "missing lane progress across controller loss")


def validate(rows):
    return check_windows(rows, takeover.check_control, takeover.MARKS, "during steady traffic")


def check_windows(rows, check_control, marks, label):
    pair = targets(RC9)
    observer = None
    traces = []
    for row, direction, builds in zip(rows, pressure.DIRECTIONS, (pair, pair[::-1]), strict=True):
        require(row.get("checked_after") is True and "failure" not in row, "unfinished capture")
        score = inspect_window(row, direction, builds, observer, check_control)
        observer = row["observer"]
        require(not score["issues"], "scheduled traffic miss")
        traces.append(takeover.trace(f"{direction} {label}", marks))
    return "\n".join(traces)


def inspect_window(row, direction, builds, observer, check_control):
    """Reconstruct routing, progress and the score even for a missed window."""
    require(row["direction"] == direction and row["builds"] == [b.identity() for b in builds],
            "wrong direction or artifacts")
    revision = row.get("observer")
    require(isinstance(revision, str) and re.fullmatch("[a-f0-9]{40}", revision)
            and observer in (None, revision), "missing or changed observer")
    check_control(row, pressure.template())
    offers, step = row["offers"], row["step"]
    require((offers["period"], offers["seconds"], offers["rate"]) == (0, demand.SECONDS, demand.TARGET),
            "different schedule")
    score = dict(issues=[], windows=[], switches=[step.copy()])
    driver.score(offers, score)
    routed = routes(row)
    progress(offers, step, routed)
    # One extra probe per generation, plus the supervisor's direct credit reads.
    new = sum(routed.values())
    takeover.check_counts(row, len(routed) - new + 1 + demand.count(step, "credit_queries"), new + 2)
    return score


def capture(archives, nginx, rows):
    pressure.exercise(archives, nginx, rows, PacedLoss)
    return validate(rows)


if __name__ == "__main__":
    pressure.main(capture, validate, __doc__)
