"""Exercise the systemd origin services on the original uninterrupted RC10 schedule."""
from argparse import Namespace
import gzip
from hashlib import sha256
import json
from pathlib import Path
import signal
import socket
import sys

from bench.rollout.receipts.reload import standby
from bench.rollout.receipts.replay import require
from bench.soak.run import BUDGET
from evidence.server_build.b9923a21.rollout import replay, run
from . import managed, receipt, switch

MARKS = ("held", "reload", "helper_exit", "first", "fresh", "released", "exited", "stopped")


def check_units(report):
    """Rebind every origin and parent reading to the same service generation."""
    units = report["units"]
    receipt.check_generations(units)
    for point in report["samples"]:
        for index, reading in enumerate(point["readings"], point["first"]):
            service = units[index]
            require(reading["identity"] == service["origin"]["identity"], "different origin process")
            row = reading["service"]
            require(row["origin"]["identity"] == reading["identity"]
                    and row["wrapper_pid"] == service["wrapper_pid"]
                    and row["wrapper_inode"] == service["wrapper_inode"]
                    and row["parent"]["group_inode"] == service["parent"]["group_inode"],
                    "service placement changed")
            receipt.check_generations([row if i == index else other for i, other in enumerate(units)])
    require(report["stopped"] == [u["origin"]["identity"]["pid"] for u in units],
            "missing service stop")


def handoff(report):
    steps = report["switches"]
    pids = [step["helper_pid"] for step in steps]
    require(len(set(pids)) == 2 and all(type(p) is int and p > 0 for p in pids)
            and pids == report["senders"], "wrong nginx reload senders")
    lines = []
    for index, step in enumerate(steps):
        require(step["helper_status"] == (0 if index == 0 else -signal.SIGKILL)
                and step["acknowledged"] is (index == 0), "different helper outcome")
        # Two workers per generation. An out-of-range slot would always
        # differ from the worker that finished the held upload.
        slot = step["first_worker"]
        require(type(slot) is int and slot in (0, 1), "invalid retiring worker")
        require(step["held_after_switch"] == BUDGET - 2 and step["credit_queries"] >= 3,
                "missing reservation after switch")
        times = [step[mark] for mark in MARKS]
        require(all(type(t) is int and t > 0 for t in times)
                and all(a < b for a, b in zip(times, times[1:])), "different handoff order")
        lines.extend([f'trace "service switch {index + 1}"', f"  from scenario {index + 1} seed 0",
                      "  observes " + ", ".join(MARKS), "  expect holds"])
        lines.extend(f"  {mark} {i}" for i, mark in enumerate(MARKS))
    return "\n".join(lines) + "\n"


class Services(run.Monitor):
    def __init__(self, args, report):
        super().__init__(args, report)
        report.update(units=[], stopped=[])

    def start_service(self, index, totals):
        port = receipt.GENERATIONS[index]
        target = self.targets[index % 2]
        root = Path("/opt/wirelab/origins") / str(port)
        for name, digest in target.record["files"].items():
            require(sha256((root / Path(name).name).read_bytes()).hexdigest() == digest,
                    "wrong installed binary")
        instance = managed.launch(port, totals)
        self.groups[index] = instance.group
        self.report["units"].append(instance.sample)
        return port, instance

    def reload_controller(self, proxy, old, new):
        return lambda index, now, step: switch.change(proxy, index, now, step)

    async def shutdown(self, instance):
        await instance.shutdown()
        require(instance.returncode == 0, "unclean service stop")
        self.report["stopped"].append(instance.pid)

    def record(self, now, event, first, *processes):
        super().record(now, event, first, *processes)
        point = self.report["samples"][-1]
        for index, row in enumerate(point["readings"], first):
            row["service"] = receipt.snapshot(receipt.GENERATIONS[index], group=self.groups[index].parent)
        point["end"] = now()

    def save(self, offers, proxy):
        super().save(offers, proxy)
        self.report["senders"] = standby.reload_senders(
            (proxy.root / "workers.log").read_text(), proxy.master.pid)

    def check_outcomes(self, report):
        super().check_outcomes(report)
        check_units(report)
        handoff(report)


def review(folder):
    report = json.loads((folder / "report.json").read_bytes())
    raw = gzip.decompress((folder / "traffic.json.gz").read_bytes())
    status = int((folder / "capture.txt").read_text())
    replay.check(report, raw, (folder / "switches.trace").read_text(), status, fallback=run.RC9)
    require(json.loads(raw)["ports"] == list(receipt.GENERATIONS), "unexpected service ports")
    check_units(report)
    require(status == 0, "traffic or measurement miss")
    return handoff(report)


if __name__ == "__main__":
    if sys.argv[1] == "--replay":
        print(review(Path(sys.argv[2])), end="")
    else:
        require({n for _, n in socket.if_nameindex()} == {"lo"}, "requires private loopback")
        nginx, fallback, writer, output = map(Path, sys.argv[1:])
        run.capture(Namespace(nginx=nginx, archives=[fallback, writer], output=output,
                              driver_cpu=None, groups=[None] * 3, rss_rollup=False), Services)
