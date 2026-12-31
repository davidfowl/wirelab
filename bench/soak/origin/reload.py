"""Hold the shared nginx limit across one reload between identical origin builds."""
import asyncio
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import signal
from tempfile import TemporaryDirectory

from bench.rollout.canary.trial import free_port
from bench.rollout.receipts.reload.outcome import retired
from bench.rollout.receipts.reload.run import Reload, until
from bench.soak import run
from . import CONNECTIONS, WORKERS, admission, capacity
from .capacity import LIMIT

OLD = LIMIT - 1


def template():
    # Keep the capacity configuration, including its zone key, across SIGHUP.
    # Make graceful exits observable. An expected limit refusal is a notice.
    return capacity.TEMPLATE.read_text().replace(
        "error_log stderr crit;", "error_log workers.log notice;"
    ).replace("limit_conn_status 503;", "limit_conn_status 503;\n            limit_conn_log_level notice;")


def digest():
    return sha256(template().encode()).hexdigest()


class Edge(Reload):
    def route(self, generation):
        config = template().replace("EDGE_PORT", str(self.port))
        self.config.write_text(config.replace("ORIGIN_PORT", str(self.origins[generation])))

    def switched(self):
        workers, events = self.state()
        retired(workers, events, 0, self.width)
        return len(workers) == 2 * self.width and all(events[w] for w in workers[:self.width])

    def finished(self):
        return len(retired(*self.state(), 0, self.width)) == self.width


def check_log(text, ports, workers):
    """Map each worker to its generation by spawn order in the master's notices."""
    if len(set(ports)) != 2 or len(workers) != 4 or len(set(workers)) != 4:
        raise ValueError("expected two distinct origins and two workers per generation")
    if not text.endswith("\n") or text.count("\n") != LIMIT + 2:
        raise ValueError("expected a complete attempt log")
    rows, split = [], [0, 0]
    for line in text.splitlines():
        pid, _, request = line.partition(" ")
        slot = workers.index(pid)
        if slot < 2 and request.startswith("POST "):
            split[slot] += 1
        rows.append((slot // 2, request))

    def passed(generation, request):
        return generation, f"{request} PASSED 127.0.0.1:{ports[generation]} 200 200"

    uploads = [passed(int(i == OLD), f"POST /sum?{i}") for i in range(LIMIT)]
    if rows[:3] != [(1, "GET /echo?busy REJECTED - - 503"), uploads[0], passed(1, "GET /echo?fresh")]:
        raise ValueError("expected local refusal, old release and fresh GET on the new generation")
    if not min(split) or sorted(rows[3:]) != sorted(uploads[1:]):
        raise ValueError("wrong upload generation, worker distribution or route")
    return dict(old=sorted(split), new=1, rejected=1, replacement=1)


async def sequence(edge, row):
    log = edge.root / "attempts.log"
    clients = [run.Peer(edge.port) for _ in range(LIMIT)]
    observers = [run.Peer(port) for port in edge.origins]
    mark = row["events"].append

    async def credits(old, new):
        readings = [dict(free=[]), dict(free=[])]
        await asyncio.gather(*(capacity.credit(peer, held, data)
                               for peer, held, data in zip(observers, (old, new), readings)))
        row["free"].append([data["last_free"] for data in readings])

    try:
        await credits(0, 0)
        await asyncio.gather(*(capacity.hold(i, clients[i]) for i in range(OLD)))
        await credits(OLD, 0)
        mark("held")
        workers, events = edge.state()
        if len(workers) != edge.width or any(events.values()):
            raise ValueError("unexpected initial workers")
        edge.route(1)
        edge.master.send_signal(signal.SIGHUP)
        # Waiting for both old exits here would deadlock the outstanding uploads.
        await until(edge.switched)
        mark("switched")
        await capacity.hold(OLD, clients[OLD])
        await credits(OLD, 1)
        mark("filled")
        await capacity.probe(edge.port, b"?busy", 503, b"busy\n", row)
        await capacity.logged(log, 1)
        await credits(OLD, 1)
        mark(f"refused({LIMIT + 1})")
        await capacity.release(0, clients[0], row)
        await capacity.logged(log, 2)
        await credits(OLD - 1, 1)
        # Infer the abstract places from the outstanding two-byte bodies.
        # The access log independently checks every upstream attempt.
        available = LIMIT - sum((run.BUDGET - value) // 2 for value in row["free"][-1])
        mark(f"released({available})")
        await capacity.probe(edge.port, b"?fresh", 200, b"?fresh", row)
        await capacity.logged(log, 3)
        await credits(OLD - 1, 1)
        mark(f"upstream({LIMIT + 2}, {available - 1})")
        await asyncio.gather(*(capacity.release(i, clients[i], row) for i in range(1, LIMIT)))
        await capacity.logged(log, LIMIT + 2)
        await credits(0, 0)
        await until(edge.finished)
        row["retired"] = len(retired(*edge.state(), 0, edge.width))
        row["proxy"] = check_log(log.read_text(), edge.origins, edge.state()[0])
    finally:
        for peer in clients + observers:
            peer.close()


def check(name, nginx, row):
    row.update(events=[], retired=0)

    def origin():
        return admission.origin_server(name, WORKERS, run.BUDGET, connections=CONNECTIONS)

    with TemporaryDirectory() as root, ExitStack() as stack, origin() as new, origin() as old:
        edge = Edge(Path(root), [free_port(), old[0], new[0]], 2)
        edge.start(nginx, stack)
        try:
            asyncio.run(asyncio.wait_for(sequence(edge, row), timeout=10))
        finally:
            row["log_rows"] = (edge.root / "attempts.log").read_text().count("\n")
    row["drained"] = True
