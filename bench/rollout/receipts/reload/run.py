"""Private nginx reload with an idle connection and one POST awaiting its final bytes."""
import argparse
import asyncio
from contextlib import ExitStack, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.qualification.aggregate import snapshot
from ...canary.trial import HOST, free_port, stop, wait_ready
from ..capture import binaries
from ..edge.account import reconcile, TIMEOUT
from ..edge.run import BODY, Supervisor, exchange, receive
from ..replay import require
from .outcome import notices, retired, validate

TEMPLATE = Path(__file__).with_name("nginx.conf.in")


async def until(check):
    async with asyncio.timeout(TIMEOUT):
        while not check():
            await asyncio.sleep(.005)


class Reload:
    def __init__(self, directory, ports, width):
        self.width = width
        self.root = directory
        self.port, *self.origins = ports
        self.config = self.root / "nginx.conf"
        self.requests = {}

    def route(self, generation):
        listener = f"{HOST}:{self.port}" + (" reuseport" if self.width == 2 else "")
        config = TEMPLATE.read_text().replace("WORKERS", str(self.width)).replace("EDGE_LISTENER", listener)
        self.config.write_text(config.replace("ORIGIN_PORT", str(self.origins[generation % 2])))

    def start(self, nginx, stack):
        self.route(0)
        (self.root / "logs").mkdir()
        command = [nginx, "-e", "stderr", "-p", str(self.root) + "/", "-c", self.config]
        if os.geteuid() == 0:
            command += ["-g", "user root;"]
        subprocess.run([*command, "-t", "-q"], check=True)
        self.master = subprocess.Popen(command)
        stack.callback(stop, self.master)
        wait_ready(self.master, self.port)

    def state(self):
        require(self.master.poll() is None, "nginx master stopped")
        return notices((self.root / "workers.log").read_text(), self.master.pid)

    async def retire_on_exit(self, supervisor, index, step):
        # No client-side event or receipt participates in this decision.
        def finished():
            workers, events = self.state()
            gone = retired(workers, events, index, self.width)
            if self.width == 2 and len(gone) == 1 and "first" not in step:
                # Keep spawn positions, not machine-specific process IDs.
                step["first"] = supervisor.now()
                step["first_worker"] = workers.index(next(iter(gone))) % self.width
            return len(gone) == self.width

        await until(finished)
        step.update(exited=supervisor.now(), graceful=True, code=0)
        await supervisor.retire(index)
        step["stopped"] = supervisor.rows[index]["exit"]

    async def get(self, pair, probe, index, peer, seq=1):
        tag, size, verb = await exchange(*pair, probe, False)
        require(tag == "on"[index % 2], "wrong GET origin")
        self.requests[probe] = peer, seq, verb, index, size

    async def change(self, supervisor, i, step):
        async with asyncio.timeout(10 + 3 * TIMEOUT), asyncio.TaskGroup() as tasks:
            with ExitStack() as peers:
                async def connect():
                    reader, writer = await asyncio.open_connection(HOST, self.port)
                    return reader, peers.enter_context(closing(writer))

                idle = await connect()
                await self.get(idle, f"idle{i}", i, f"idle{i}")
                old = supervisor.processes[i]
                port = supervisor.ports[i % 2]

                def accepted():
                    return snapshot(old.pid, (port,))["accepted"]

                await until(lambda: not accepted())
                upload, writer = await connect()
                writer.transport.pause_reading()
                probe = str(i + 1)
                head = (f"POST /?{probe}- HTTP/1.1\r\nHost: a\r\nX-Probe: {probe}\r\n"
                        f"Content-Length: {len(BODY)}\r\nConnection: close\r\n\r\n").encode()
                writer.write(head + BODY[:1])
                await writer.drain()
                await until(lambda: accepted() == [0])
                step["held"] = supervisor.now()
                workers, events = self.state()
                require(len(workers) == (i + 1) * self.width and
                        all(not events[w] for w in workers[-self.width:]), "unexpected worker")
                require(not idle[0].at_eof(), "idle closed before reload")
                self.route(i + 1)
                step["reload"] = supervisor.now()
                self.master.send_signal(signal.SIGHUP)
                retirement = tasks.create_task(self.retire_on_exit(supervisor, i, step))

                # The old worker gives up its listener before closing idle peers.
                # This barrier orders the test GET only. Retirement watches the master.
                require(await idle[0].read(1) == b"", "unexpected idle data")
                step["idle"] = supervisor.now()
                if self.width == 2:
                    # Hold the POST across the first clean exit. The supervisor
                    # still decides when to stop from worker notices alone.
                    await until(lambda: "first" in step)
                    require(old.returncode is None and "stop" not in supervisor.rows[i],
                            "first worker exit stopped the origin")
                fresh = await connect()
                await self.get(fresh, f"fresh{i}", i + 1, f"fresh{i}")
                step["fresh"] = supervisor.now()
                require(accepted() == [0] and "exited" not in step, "old upload lost during reload")
                step["released"] = supervisor.now()
                writer.write(BODY[1:])
                await writer.drain()
                await retirement

                # Even the client's transport has not read the POST reply yet.
                writer.transport.resume_reading()
                tag, size, verb = await receive(upload, probe, "POST", len(BODY))
                require(tag == "on"[i] and await upload.read(1) == b"", "wrong POST outcome")
                self.requests[probe] = probe, 1, verb, i, size
                step["reply"] = supervisor.now()
                await self.get(fresh, f"next{i}", i + 1, f"fresh{i}", 2)

    def account(self, data):
        workers, events = self.state()
        require(len(workers) == 3 * self.width and all(not events[w] for w in workers[-self.width:]),
                "unexpected worker generation")
        attempts = []
        for line in (self.root / "attempts.log").read_text().splitlines():
            row, pid = line.rsplit(" ", 1)
            probe = row.split()[0]
            require(probe in self.requests and pid in events, "unknown request or worker")
            generation, slot = divmod(workers.index(pid), self.width)
            require(generation == self.requests[probe][3], "wrong nginx worker generation")
            if self.width == 2 and self.requests[probe][2] == "POST":
                data["switches"][generation]["upload_worker"] = slot
            attempts.append(row)
        data["connections"] = reconcile(attempts, self.requests, self.origins)
        data["attempts"] = len(attempts)


async def exercise(nginx, commands, data, root):
    ports = [free_port() for _ in range(3)]
    require(len(set(ports)) == 3, "duplicate port")
    proxy = Reload(root, ports, data["workers"])
    supervisor = Supervisor(commands, proxy.origins, data["rows"])
    try:
        await supervisor.start(0)
        with ExitStack() as stack:
            proxy.start(nginx, stack)
            for index in range(2):
                await supervisor.start(index + 1)
                data["switches"].append({})
                await proxy.change(supervisor, index, data["switches"][-1])
            await supervisor.retire(2)
            proxy.account(data)
    finally:
        for proc in supervisor.processes.values():
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
        for row in data["rows"]:
            for unused in ("counts", "witness"):
                row.pop(unused, None)


def capture(args):
    def identify():
        commands, builds = binaries(args.server, args.previous, args.candidate)
        return commands, builds, sha256(args.nginx.read_bytes()).hexdigest()

    commands, builds, nginx = identify()
    data = dict(server=args.server, builds=builds, nginx=nginx, workers=args.workers, rows=[], switches=[])
    with args.output.open("x") as out:
        try:
            with TemporaryDirectory() as tmp:
                asyncio.run(exercise(args.nginx.resolve(), commands, data, Path(tmp)))
            require(identify() == (commands, builds, nginx), "binary changed")
            validate(data)
        except BaseException as error:
            data["failure"] = type(error).__name__
            raise
        finally:
            print(json.dumps(data, indent=2), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=["C#", "Blood", "Rattle"])
    parser.add_argument("--workers", type=int, choices=(1, 2), default=1)
    for name in ("nginx", "previous", "candidate", "output"):
        parser.add_argument(name, type=Path)
    capture(parser.parse_args())
