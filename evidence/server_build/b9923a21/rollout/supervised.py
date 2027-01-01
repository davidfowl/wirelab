"""Continuous RC9 → RC10 writer → RC9 rehearsal with a fresh primary lost at each switch."""
import asyncio
from functools import partial
import gzip
import json
from pathlib import Path
import re
import signal
import sys

from bench.rollout.receipts.reload import controller, standby
from bench.rollout.receipts.reload.outcome import retired
from bench.rollout.receipts.replay import positive, require
from bench.soak import paced
from bench.soak.run import BUDGET, ask
from . import early_loss, paced_loss, pressure, replay, run, takeover


async def change(proxy, hosts, index, now, step):
    replacement = (run.driver.template().replace("EDGE_PORT", str(proxy.port))
                   .replace("ORIGIN_PORT", str(proxy.origins[index + 1])))
    await controller.interrupt(proxy.master, proxy.config, replacement, hosts, now, step)
    workers, events, gone = await standby.first_retirement(proxy.state, proxy.width, index)
    step.update(first=now(), first_worker=workers.index(next(iter(gone))) % proxy.width,
                at_first=dict(workers=workers, events=events))
    step["held_after_loss"] = int(await ask(proxy.origins[index], b"/free"))
    step["credit_queries"] += 1
    require(step["held_after_loss"] == BUDGET - 2, "upload no longer held")
    step["takeover"] = now()
    await asyncio.sleep(paced_loss.OBSERVE / paced.SECOND)
    step["observed"] = now()


class Monitor(run.Monitor):
    def reload_controller(self, proxy, old, new):
        self.proxy = proxy
        return partial(change, proxy, (old, new))

    def record(self, now, event, first, *processes):
        super().record(now, event, first, *processes)
        if event == "exited":
            workers, events = self.proxy.state()
            step = self.report["switches"][first]
            step["at_exit"] = dict(workers=workers, events=events)

    def save(self, offers, proxy):
        super().save(offers, proxy)
        self.report["reload_senders"] = standby.reload_senders(
            (proxy.root / "workers.log").read_text(), proxy.master.pid)

    def check_outcomes(self, report):
        super().check_outcomes(report)
        # Fail capture itself on a missed handoff, even before offline replay.
        with gzip.open(self.output / "traffic.json.gz", "rb") as stream:
            traffic = json.load(stream)
        handoffs(report, traffic["workers"])
        progress(traffic, report["switches"])


def handoffs(report, workers):
    """Bind the two crashes to the same middle origin and the master's complete worker history."""
    steps = report["switches"]
    require(len(steps) == 2 and len(workers) == 6, "expected two switches")
    senders = [step["primary_pid"] for step in steps]
    require(all(map(positive, senders)) and len(set(senders)) == 2 and report["reload_senders"] == senders,
            "wrong reload senders")
    traces = []
    for i, (step, label) in enumerate(zip(steps, pressure.DIRECTIONS, strict=True)):
        times = [step[key] for key in early_loss.MARKS]
        require(all(map(positive, times)) and all(a < b for a, b in zip(times, times[1:])), "wrong loss order")
        require(step["controller_exit"] == -signal.SIGKILL and step["channel_eof"] is True,
                "expected loss without acknowledgement")
        writers = step["writers"]
        require(writers == step["retained"] and len(writers) == len(set(writers)) == 2
                and all(map(positive, writers)), "lost a writer")
        require(step["held_after_loss"] == BUDGET - 2 and step["credit_queries"] >= 3,
                "wrong held credit")
        old = workers[2*i:2*i+2]
        first, last = step["at_first"], step["at_exit"]
        require(first["workers"] == last["workers"] == workers[:2*i+4], "different worker generation")
        worker, = retired(first["workers"], first["events"], i, 2)
        require(old.index(worker) == step["first_worker"] and all(first["events"][w] for w in old),
                "wrong first worker")
        require(retired(last["workers"], last["events"], i, 2) == set(old), "incomplete retirement")
        traces.append(takeover.trace(f"{label} without acknowledgement", early_loss.MARKS))
    require(steps[0]["writers"][1] == steps[1]["writers"][0], "different middle origin")
    return "\n".join(traces)


def progress(traffic, steps):
    """The normal replay already checks every route, request, reply and offer identity."""
    workers = traffic["workers"]
    routed = {}
    for line in traffic["log"].splitlines():
        pid, tag, _ = line.split(" ", 2)
        routed[int(tag)] = workers.index(pid) // 2
    for i, step in enumerate(steps):
        cutoff = step["takeover"] + paced_loss.OBSERVE
        require(cutoff <= step["observed"] < step["fresh"], "short takeover window")
        for lane in traffic["offers"]["lanes"]:
            before = during = after = False
            for tag, state, begin, end in lane["turns"]:
                if state != "checked":
                    continue
                if routed[tag] == i:
                    require(begin < step["first"], "old worker served a late start")
                    before |= end < step["reload"]
                elif routed[tag] == i + 1:
                    during |= step["takeover"] <= begin and end <= cutoff
                    after |= begin > step["stopped"]
            require(before and during and after, "lane lost progress")


def review(folder):
    report = json.loads((folder / "report.json").read_bytes())
    raw = gzip.decompress((folder / "traffic.json.gz").read_bytes())
    status = int((folder / "exit.txt").read_text())
    replay.check(report, raw, (folder / "switches.trace").read_text(), status, fallback=run.RC9)
    require(status == 0, "traffic or measurement miss")
    machine = (folder / "machine.txt").read_text().splitlines()
    require(machine[0] == "rollout-supervised" and re.fullmatch("[0-9a-f]{40} [1-9][0-9]* 1", machine[1])
            and machine[2] == f"{machine[1].split()[0]} Linux X64"
            and machine[3:7] == [run.RC9, run.RC10, run.PROBE, run.targets(run.RC9)[1].record["harness"]]
            and machine[-3:] == [report["nginx"], *[b["archive"] for b in report["builds"]]],
            "different hosted inputs")
    traffic = json.loads(raw)
    trace = handoffs(report, traffic["workers"])
    progress(traffic, report["switches"])
    return trace


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--replay":
        print(review(Path(sys.argv[2])), end="")
    else:
        run.main(Monitor)
