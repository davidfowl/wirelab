"""Lose the reload controller while a POST is still owned by an old nginx worker."""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
import json
import multiprocessing
import os
import resource
from pathlib import Path
import signal
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic_ns, sleep

from bench.rollout.receipts.reload.outcome import notices, retired
from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import outcomes
from evidence.server_build import edge, reader
from .run import driver, PROBE, RC10

BASE = Path(__file__).resolve().parent.parent
MARKS = ("held", "reload", "first", "lost", "takeover", "fresh", "released", "exited", "stopped")


def pipes(origins):
    return [os.fstat(host.stdin.fileno()).st_ino for host in origins]


class Standby(driver.Proxy):
    """Both controllers hold the stdin writers before the first upload.

    The standby owns the subprocess handles. Only the primary writes the
    new configuration and signals the master. No listener changes hands.
    """
    def primary(self, channel, start):
        require(channel.recv() == "reload", "missing reload command")
        self.route(1)
        reload_at = monotonic_ns() - start
        os.kill(self.master.pid, signal.SIGHUP)
        reported = False
        while True:
            workers, events = notices((self.root / "workers.log").read_text(), self.master.pid)
            gone = retired(workers, events, 0, self.width)
            if len(gone) == 1 and all(events[w] for w in workers[:2]) and not reported:
                channel.send(dict(reload=reload_at, first=monotonic_ns() - start,
                                  first_worker=workers.index(next(iter(gone))), writers=pipes(self.hosts)))
                reported = True
            if len(gone) == 2:
                self.hosts[0].stdin.close()
                channel.send("retire")
                return
            sleep(.005)

    def supervise(self, stack, hosts, start):
        self.hosts = hosts
        # Fork once, before starting asyncio or creating any client sockets.
        ctx = multiprocessing.get_context("fork")
        self.channel, child = ctx.Pipe()
        stack.callback(self.channel.close)
        self.controller = ctx.Process(target=self.primary, args=(child, start))
        self.controller.start()
        child.close()
        stack.callback(self.stop_controller)

    def stop_controller(self):
        if self.controller.is_alive():
            self.controller.kill()
        self.controller.join(timeout=2)

    async def reload(self, index, now, step):
        await self.request_reload(index, step)
        await self.lose_controller(now, step)

    async def request_reload(self, index, step):
        require(index == 0, "expected one reload")
        self.channel.send("reload")
        await driver.until(lambda: self.channel.poll())
        step.update(self.channel.recv())

    def confirm_loss(self, now, step):
        self.stop_controller()
        require(self.controller.exitcode == -signal.SIGKILL, "primary did not die at the barrier")
        step.update(lost=now(), controller_exit=self.controller.exitcode)
        require(all(host.poll() is None for host in self.hosts), "lost an origin")
        step["retained"] = pipes(self.hosts)
        # Reconstruct from the master's notices after the loss. Never use
        # the dead primary's count to authorize retirement.
        workers, events = self.state()
        step["at_loss"] = dict(workers=workers, events=events)
        require(len(retired(workers, events, 0, 2)) == 1, "expected one old worker still serving")

    async def lose_controller(self, now, step):
        self.confirm_loss(now, step)
        step["held_after_loss"] = int(await run.ask(self.origins[0], b"/free"))
        step["credit_queries"] += 1
        require(step["held_after_loss"] == run.BUDGET - 2, "upload no longer held")
        step["takeover"] = now()


def target():
    return edge.select_probe(BASE, RC10, PROBE)


def check_handoff(row, template, *, marks=MARKS, snapshot="at_loss"):
    require(row["runtime"] == "11.0.1" and row["processors"] == 4 and row["heap"] == run.HEAP_LIMIT
            and list(row["nofile"]) == [512, 512], "different local process limits")
    require(row["template"] == sha256(template.encode()).hexdigest(), "different route")
    require(f'{row["nginx"]}  peers/nginx/objs/nginx' in (BASE / "interop/SHA256SUMS").read_text().splitlines(),
            "different nginx")
    step = row["step"]
    times = [step[m] for m in marks]
    require(all(type(t) is int and t >= 0 for t in times) and all(a < b for a, b in zip(times, times[1:])),
            "wrong takeover order")
    require(step["controller_exit"] == -signal.SIGKILL and step["writers"] == step["retained"]
            and len(step["writers"]) == len(set(step["writers"])) == 2, "missing controller or writers")
    workers = row["workers"]
    require(workers == step[snapshot]["workers"], "different workers after takeover")
    first, = retired(workers, step[snapshot]["events"], 0, 2)
    require(workers.index(first) == step["first_worker"], "wrong first exit")
    require(all(step[snapshot]["events"][w] for w in workers[:2]), "no graceful notice before takeover")
    require(retired(workers, row["events"], 0, 2) == set(workers[:2]), "incomplete retirement")
    old, new = row["ports"]
    require(old != new, "same origin")
    require(row["exits"] == [0, 0], "failed drain")


def check_control(row, template, *, marks=MARKS, snapshot="at_loss"):
    check_handoff(row, template, marks=marks, snapshot=snapshot)
    step = row["step"]
    require(step["held_after_loss"] == run.BUDGET - 2 and step["free"] == row["free"] == run.BUDGET,
            "wrong upload credit")
    require(step["credit_queries"] >= 3, "missing credit check")


def check_probes(row, get, post):
    workers = row["workers"]
    old, new = row["ports"]
    require(get.split()[0] in workers[2:] and
            get == f'{get.split()[0]} -2 GET /echo PASSED 127.0.0.1:{new} 200 200', "wrong fresh GET")
    owner = workers[1 - row["step"]["first_worker"]]
    require(post == f"{owner} -1 POST /sum PASSED 127.0.0.1:{old} 200 200", "wrong held POST")


def check_counts(row, old, new):
    for record, count in zip(row["outcomes"], (old, new), strict=True):
        totals = outcomes.validate("C#", record)
        require(totals["Completed"] == count == sum(totals.values()), "wrong completion count")


def trace(label, marks=MARKS):
    return (f'trace "{label}"\n  from scenario 1 seed 0\n  observes ' + ", ".join(marks)
            + "\n  expect holds\n" + "".join(f"  {m} {i}\n" for i, m in enumerate(marks)))


def validate(row):
    require(row["build"] == target().identity(), "different build")
    check_control(row, driver.template())
    get, post = row["attempts"]
    check_probes(row, get, post)
    check_counts(row, row["step"]["credit_queries"] + 1, 2)
    return trace("controller loss")


def environment(nginx, row, template):
    require({n for _, n in socket.if_nameindex()} == {"lo"}, "use tools/netns.py")
    row.update(nginx=edge.fingerprint(nginx), runtime=reader._runtime(),
               processors=int(os.environ["DOTNET_PROCESSOR_COUNT"]),
               heap=int(os.environ["DOTNET_GCHeapHardLimit"], 16), nofile=resource.getrlimit(resource.RLIMIT_NOFILE),
               observer=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
               template=sha256(template.encode()).hexdigest(), step={}, outcomes=[{}, {}])
    require(f'{row["nginx"]}  peers/nginx/objs/nginx' in (BASE / "interop/SHA256SUMS").read_text().splitlines(),
            "wrong nginx")


def capture(archive, nginx, row):
    environment(nginx, row, driver.template())
    selected = target()
    row["build"] = selected.identity()
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        command, verify = edge.stage(root, archive, selected)
        verify()
        with ExitStack() as stack:
            ports, hosts = zip(*(driver.start(stack, command, os.sched_getaffinity(0), totals)
                                 for totals in row["outcomes"]))
            proxy = Standby(root, [driver.free_port(), *ports], 2)
            proxy.start(nginx.resolve(), stack)
            start = monotonic_ns()
            proxy.supervise(stack, hosts, start)
            asyncio.run(driver.swap(proxy, 0, hosts[0], lambda: monotonic_ns() - start, row["step"]))
            row["free"] = int(asyncio.run(run.ask(ports[1], b"/free")))
            row["workers"], row["events"] = proxy.state()
            row.update(ports=ports, attempts=(root / "attempts.log").read_text().splitlines())
        row["exits"] = [host.returncode for host in hosts]
        verify()
        require(row["nginx"] == edge.fingerprint(nginx), "changed nginx")
    return validate(row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("archive", "nginx", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    report = {}
    with args.output.open("x") as stream:
        try:
            print(capture(args.archive, args.nginx, report), end="")
        finally:
            print(json.dumps(report, indent=2), file=stream)
