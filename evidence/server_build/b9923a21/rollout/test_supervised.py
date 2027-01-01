"""Synthetic controls and an optional private two-switch smoke test without load."""
import asyncio
from contextlib import ExitStack
from copy import deepcopy
import gzip
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic_ns
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from bench.rollout.receipts.reload import controller, standby
from bench.rollout.receipts.reload.outcome import GRACEFUL
from bench.rollout.receipts.replay import require
from bench.soak import paced
from bench.soak.run import BUDGET, ask
from evidence.server_build import edge
from . import early_loss, paced_loss, run, supervised, takeover

driver = run.driver


class Supervised(TestCase):
    def setUp(self):
        self.workers = list("123456")
        self.steps = []
        self.report = dict(switches=self.steps, reload_senders=[7, 8])
        for i in range(2):
            workers = self.workers[:4 + 2*i]
            events = {w: GRACEFUL if j <= 2*i else [] for j, w in enumerate(workers)}
            events[workers[2*i+1]] = GRACEFUL[:1]
            first = dict(workers=workers, events=events)
            last = deepcopy(first)
            last["events"][workers[2*i+1]] = GRACEFUL
            step = dict(zip(early_loss.MARKS, range(1 + i*20, 10 + i*20), strict=True))
            self.steps.append(dict(step, primary_pid=7+i, controller_exit=-9, channel_eof=True,
                                   writers=[10+i, 11+i], retained=[10+i, 11+i], first_worker=0,
                                   at_first=first, at_exit=last, held_after_loss=BUDGET-2, credit_queries=3))

    def test_both_losses(self):
        self.assertEqual(supervised.handoffs(self.report, self.workers),
                         (Path(__file__).parent / "early.trace").read_text())
        for change in (dict(reload_senders=[7]), dict(reload_senders=[7, 8, 8]), dict(reload_senders=[8, 7])):
            with patch.dict(self.report, change), self.assertRaises(ValueError):
                supervised.handoffs(self.report, self.workers)
        for step in self.steps:
            for change in (dict(controller_exit=0), dict(channel_eof=False), dict(lost=step["first"]),
                           dict(held_after_loss=BUDGET), dict(retained=[21, 22]), dict(first_worker=1),
                           dict(writers=[21, 22], retained=[21, 22]), dict(at_exit=step["at_first"])):
                with self.subTest(change=change), patch.dict(step, change), self.assertRaises(ValueError):
                    supervised.handoffs(self.report, self.workers)

    def test_one_lane_cannot_hide_a_missed_window(self):
        turns = []
        for i, step in enumerate(self.steps):
            start = (2*i + 1) * paced.SECOND
            finish = start + paced_loss.OBSERVE
            step.update(reload=start-10, first=start-1, takeover=start, observed=finish,
                        fresh=finish+1, stopped=finish+3)
            turns += [[3*i, "checked", start-20, start-12], [3*i+1, "checked", start, finish],
                      [3*i+2, "checked", finish+4, finish+5]]
        traffic = dict(workers=self.workers, log="".join(f"{pid} {i} fields\n" for i, pid in enumerate("133355")),
                       offers=dict(lanes=[dict(turns=turns), dict(turns=deepcopy(turns))]))
        supervised.progress(traffic, self.steps)
        for i in (1, 4):
            turns[i][3] += 1
            with self.assertRaisesRegex(ValueError, "lane lost"):
                supervised.progress(traffic, self.steps)
            turns[i][3] -= 1

    def test_capture_rejects_missing_primary_even_before_replay(self):
        with TemporaryDirectory() as tmp:
            args = SimpleNamespace(output=Path(tmp), groups=[], rss_rollup=False)
            with gzip.open(args.output / "traffic.json.gz", "wt") as stream:
                json.dump(dict(workers=self.workers), stream)
            self.report["reload_senders"].pop()
            monitor = supervised.Monitor(args, self.report)
            with patch.object(run.Monitor, "check_outcomes"), self.assertRaisesRegex(ValueError, "senders"):
                monitor.check_outcomes(self.report)

    def test_ordinary_counted_rollout_is_not_controller_loss_evidence(self):
        with self.assertRaisesRegex(ValueError, "different hosted inputs"):
            supervised.review(Path(__file__).parent / "counted")

    def test_closed_reader_or_duplicate_writer(self):
        with ExitStack() as stack:
            reader, old = os.pipe()
            new_reader, new = os.pipe()
            for fd in (old, new_reader, new):
                stack.callback(os.close, fd)
            try:
                self.assertEqual(controller.writers((old, new)), [os.fstat(fd).st_ino for fd in (old, new)])
                with self.assertRaises(ValueError):
                    controller.writers((old, old))
            finally:
                os.close(reader)
            with self.assertRaises(ValueError):
                controller.writers((old, new))


async def switches(stack, root, nginx, commands, report):
    cpus = os.sched_getaffinity(0)
    port, current = driver.start(stack, commands[0], cpus, report["outcomes"][0])
    proxy = driver.Proxy(root, [driver.free_port(), port], 2)
    proxy.start(nginx, stack)
    start = monotonic_ns()

    def now():
        return monotonic_ns() - start

    for i in range(2):
        step = {}
        report["switches"].append(step)
        port, new = await asyncio.to_thread(driver.start, stack, commands[1-i], cpus, report["outcomes"][i+1])
        proxy.origins.append(port)

        def observe(event):
            if event == "exited":
                workers, events = proxy.state()
                step["at_exit"] = dict(workers=workers, events=events)

        async with asyncio.timeout(paced.EXCHANGE_TIMEOUT):
            await driver.swap(proxy, i, current, now, step, observe,
                              change=lambda *args: supervised.change(proxy, (current, new), *args))
        current = new
    report["reload_senders"] = standby.reload_senders((root / "workers.log").read_text(), proxy.master.pid)
    require(int(await ask(port, b"/free")) == BUDGET, "rollback credit")
    workers = proxy.state()[0]
    report["attempts"] = driver.account((root / "attempts.log").read_text(), proxy.origins, workers,
                                       dict(attempted=0, failed=0, lanes=[]), report["switches"])
    return supervised.handoffs(report, workers)


def smoke(nginx, archives):
    report = {}
    takeover.environment(nginx, report, driver.template())
    report.update(switches=[], outcomes=[{}, {}, {}])
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        commands, checks = zip(*(edge.stage(root / str(i), path, target)
                                 for i, (path, target) in enumerate(zip(archives, run.targets(run.RC9), strict=True))))
        for check in checks:
            check()
        with ExitStack() as stack:
            trace = asyncio.run(switches(stack, root, nginx, commands, report))
        for check in checks:
            check()
        run.check_outcomes(report)
        require(edge.fingerprint(nginx) == report["nginx"], "changed nginx")
        print(trace, end="")


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve(), list(map(Path, sys.argv[2:])))
