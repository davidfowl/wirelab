"""Rehearse RC9 → RC10 → RC9 on a single paced clock, keeping the original turns."""
import argparse
from contextlib import redirect_stdout
import gzip
from hashlib import sha256
from importlib import import_module
import json
from pathlib import Path

from bench.rollout.receipts.replay import require
from bench.soak import paced, run
from bench.soak.origin import demand, outcomes
from evidence.server_build import edge
from . import samples

driver = import_module("evidence.server_build.97696b55.rollout.run")
RC6 = "1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7"
RC9 = "5fcf11ef45df59f7a0766c916a72c66eeee419c3"
RC10 = "b9923a213f3c5b19a75e137ca252a088fd195573"
PROBE = "65a2276205b3ba8774af704f70c7cc923979a944"
SECONDS = 24 * demand.SECONDS
SWITCHES = (demand.SECONDS, 22 * demand.SECONDS)
PAIRED = ("ready", "held", "fresh", "exited")


def targets(fallback=RC6):
    return (edge.select(driver.BASE / fallback[:8], "dotnet", fallback),
            edge.select_probe(driver.BASE / RC10[:8], RC10, PROBE))


def check_outcomes(report):
    """Each process reports after drain. Never combine the two fallback lifetimes."""
    counts = report.get("outcomes")
    require(isinstance(counts, list) and len(counts) == 3, "expected three outcome reports")
    steps = report["switches"]
    require(len(steps) == 2 and all("credit_queries" in s for s in steps), "missing credit queries")
    # Each outgoing origin serves a reservation check and a final refund check.
    # The last process serves only the final /free outside of nginx.
    queries = [demand.count(step, "credit_queries") for step in steps]
    require(min(queries) >= 2, "missing reservation or refund check")
    for i, (totals, attempts, direct) in enumerate(zip(counts, report["attempts"], [*queries, 1], strict=True)):
        outcomes.validate("C#", totals)
        require(type(attempts) is int and attempts > 0 and
                totals["Completed"] == attempts + direct == sum(totals.values()),
                f"exchange count for generation {i}")


class Monitor:
    switches = SWITCHES
    targets = staticmethod(lambda: targets(RC9))
    check_outcomes = staticmethod(check_outcomes)

    def __init__(self, args, report):
        self.targets = self.targets()
        for target in self.targets:
            require(target.record.get("outcome_args") == [*target.record["route_args"], "--outcomes"],
                    "both applications must support outcome reporting")
        self.groups = args.groups
        self.rss_rollup = args.rss_rollup
        self.output = args.output
        self.report = report

    def record(self, now, event, first, *processes):
        begin = now()
        readings = [samples.sample(self.groups[first + offset], child.pid, rss_rollup=self.rss_rollup)
                    for offset, child in enumerate(processes)]
        self.report["samples"].append(dict(event=event, first=first, begin=begin, end=now(), readings=readings))

    def save(self, offers, proxy):
        # The retained nginx fields are worker, ordinal, fixture route, limit
        # status, loopback upstream and two statuses. Never include request bodies.
        data = dict(offers=offers, workers=proxy.state()[0], ports=proxy.origins,
                    log=(proxy.root / "attempts.log").read_text())
        raw = json.dumps(data, separators=(",", ":")).encode()
        self.report["traffic_sha256"] = sha256(raw).hexdigest()
        with (self.output / "traffic.json.gz").open("xb") as f:
            f.write(gzip.compress(raw, compresslevel=3, mtime=0))


def measurement_groups(report):
    expected = [("baseline", 0)]
    generation = 0
    for second in range(demand.SECONDS, SECONDS, demand.SECONDS):
        expected.append(("window", generation))
        if second in SWITCHES:
            expected.extend((event, generation) for event in PAIRED)
            generation += 1
    expected.append(("end", 2))
    groups = [[], [], []]
    last = 0
    for (event, first), row in zip(expected, report["samples"], strict=True):
        require((row["event"], row["first"]) == (event, first), "unexpected generation")
        require(last <= row["begin"] <= row["end"], "sampling order")
        last = row["end"]
        require(len(row["readings"]) == (2 if event in PAIRED else 1), "incomplete overlap")
        if event in PAIRED:
            step = report["switches"][first]
            following = dict(ready="held", held="reload", fresh="released", exited="stopped")[event]
            require(step[event] <= row["begin"] <= row["end"] <= step[following], "outside overlap")
        for offset, sample in enumerate(row["readings"]):
            groups[first + offset].append(sample)
    for key in ("pid", "group_inode"):
        require(len({records[0]["identity"][key] for records in groups}) == 3, "reused origin identity")
    return groups


def measurements(report):
    for records in measurement_groups(report):
        samples.validate(records)


def schedule(report):
    require(report["seconds"] == SECONDS and report["rate"] == demand.TARGET, "different workload")
    for due, step in zip(SWITCHES, report["switches"], strict=True):
        times = [step[name] for name in ("launch", "ready", *driver.MARKS)]
        require(all(type(n) is int for n in times) and all(a < b for a, b in zip(times, times[1:])),
                "wrong retirement order")
        require(due * paced.SECOND <= times[0] and times[-1] < (due + demand.SECONDS) * paced.SECOND,
                "switch missed its window")
        require(step["free"] == run.BUDGET and step["steady_replies"] > 0, "incomplete retirement")


def capture(args, monitor=Monitor):
    report = dict(seconds=SECONDS, rate=demand.TARGET, switches=[], windows=[],
                  outcomes=[{}, {}, {}], issues=[], samples=[])
    with (args.output / "report.json").open("x") as output:
        try:
            observer = monitor(args, report)
            with (args.output / "switches.trace").open("x") as trace, redirect_stdout(trace):
                driver.capture(args, report, monitor=observer)
            schedule(report)
            measurements(report)
        except BaseException as exc:
            report["failure"] = type(exc).__name__
            raise
        finally:
            print(json.dumps(report, indent=2), file=output)


def main(monitor=Monitor):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nginx", type=Path)
    parser.add_argument("archives", type=Path, nargs=2)
    parser.add_argument("output", type=Path)
    parser.add_argument("--groups", type=Path, nargs=3, required=True)
    parser.add_argument("--rss-rollup", action="store_true", help="also time and record smaps_rollup RSS")
    parser.set_defaults(driver_cpu=None)
    capture(parser.parse_args(), monitor)


if __name__ == "__main__":
    main()
