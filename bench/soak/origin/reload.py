"""Hold the shared nginx limit across one reload between two origin processes."""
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
from . import CONNECTIONS, WORKERS, admission, capacity, sockets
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


def check_refill(text, ports, workers):
    """After the outgoing workers exit, every place belongs to the replacement."""
    lines = text.splitlines(keepends=True)
    first = LIMIT + 2
    result = check_log("".join(lines[:first]), ports, workers)
    if len(lines) != first + LIMIT + 1 or not text.endswith("\n"):
        raise ValueError("expected a full refill and one local refusal")
    requests = []
    for line in lines[first:]:
        pid, _, request = line.rstrip("\n").partition(" ")
        if pid not in workers[2:]:
            raise ValueError("retired worker served a new request")
        requests.append(request)
    expected = [f"POST /sum?{i} PASSED 127.0.0.1:{ports[1]} 200 200" for i in range(LIMIT, 2 * LIMIT)]
    if requests[0] != "GET /echo?full REJECTED - - 503" or sorted(requests[1:]) != sorted(expected):
        raise ValueError("wrong refill route, order or upload identity")
    return dict(result, refilled=LIMIT, rejected=2)


def endpoint(table, port):
    """Inspect the old loopback port in this trial's private Linux namespace."""
    target = f"{sockets.LOOPBACK:08X}:{port:04X}"
    states = []
    lines = table.splitlines()
    if not lines or lines[0].split()[1:4] != ["local_address", "rem_address", "st"]:
        raise ValueError("expected the IPv4 TCP table")
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 10:
            raise ValueError("truncated TCP entry")
        if fields[1] == target:
            states.append(fields[3])
    return [states.count(sockets.LISTEN), states.count("01")]


async def observe(old, port, row, expected):
    table = Path("/proc") / str(old.pid) / "net/tcp"

    def reached():
        if old.poll() is not None:
            raise ValueError("outgoing origin exited with uploads pending")
        row["pending"] = endpoint(table.read_text(), port)
        return row["pending"] == expected

    await until(reached)
    if old.poll() is not None:
        raise ValueError("outgoing origin exited during observation")
    row["listener"].append(row.pop("pending"))


async def stop_accepting(old, port, row):
    row["listener"] = []
    await observe(old, port, row, [1, OLD])
    row["events"].append("stopping")
    old.stdin.close()
    old.stdin = None  # communicate() will still check the drain report and exit.
    await observe(old, port, row, [0, OLD])
    row["events"].append(f"offline({OLD})")


async def sequence(edge, row, draining=None):
    log = edge.root / "attempts.log"
    clients = [run.Peer(edge.port) for _ in range(LIMIT)]
    observers = [run.Peer(port) for port in edge.origins]
    mark = row["events"].append

    async def credits(old, new):
        readings = [dict(free=[]), dict(free=[])]
        await asyncio.gather(*(capacity.credit(peer, held, data)
                               for peer, held, data in zip(observers, (old, new), readings)
                               if held is not None))
        # After stop there is no old listener to query. Never invent a refund.
        row["free"].append([data.get("last_free") for data in readings])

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
        if draining is not None:
            # Match the listener inode before closing either control channel.
            sockets.snapshot(draining.pid, edge.origins[0])
            observers[0].close()
            await stop_accepting(draining, edge.origins[0], row)
        await capacity.probe(edge.port, b"?busy", 503, b"busy\n", row)
        await capacity.logged(log, 1)
        await credits(OLD if draining is None else None, 1)
        mark(f"refused({LIMIT + 1})")
        await capacity.release(0, clients[0], row)
        await capacity.logged(log, 2)
        remaining = OLD - 1
        await credits(remaining if draining is None else None, 1)
        # Infer the abstract places from the outstanding two-byte bodies.
        # The access log independently checks every upstream attempt.
        old_free, new_free = row["free"][-1]
        if old_free is None:
            # The checksum and EOF account for the first release. Count the
            # remaining sockets independently before probing the replacement.
            await observe(draining, edge.origins[0], row, [0, remaining])
        else:
            remaining = (run.BUDGET - old_free) // 2
        available = LIMIT - remaining - (run.BUDGET - new_free) // 2
        mark(f"released({available})")
        await capacity.probe(edge.port, b"?fresh", 200, b"?fresh", row)
        await capacity.logged(log, 3)
        await credits(remaining if draining is None else None, 1)
        mark(f"upstream({LIMIT + 2}, {available - 1})")
        await asyncio.gather(*(capacity.release(i, clients[i], row) for i in range(1, LIMIT)))
        await capacity.logged(log, LIMIT + 2)
        await credits(0 if draining is None else None, 0)
        await until(edge.finished)
        row["retired"] = len(retired(*edge.state(), 0, edge.width))
        if draining is None:
            row["proxy"] = check_log(log.read_text(), edge.origins, edge.state()[0])
            return
        await until(lambda: draining.poll() is not None)
        if draining.returncode:
            raise ValueError("outgoing origin failed during drain")
        mark("drained")
        await asyncio.gather(*(capacity.hold(LIMIT + i, peer) for i, peer in enumerate(clients)))
        await credits(None, LIMIT)
        mark(f"refilled({LIMIT})")
        await capacity.probe(edge.port, b"?full", 503, b"busy\n", row)
        await capacity.logged(log, LIMIT + 3)
        await credits(None, LIMIT)
        mark(f"refused({2 * LIMIT + 3})")
        await asyncio.gather(*(capacity.release(LIMIT + i, peer, row) for i, peer in enumerate(clients)))
        await capacity.logged(log, 2 * LIMIT + 3)
        await credits(None, 0)
        row["proxy"] = check_refill(log.read_text(), edge.origins, edge.state()[0])
        mark(f"recovered({LIMIT})")
    finally:
        for peer in clients + observers:
            peer.close()


def start(stack, name, command):
    # Resolve the executable and its native verdict at process launch. Restore
    # the previous command before starting the other generation.
    previous = run.SERVERS[name]
    run.SERVERS[name] = command
    try:
        return stack.enter_context(admission.origin_process(name, WORKERS, run.BUDGET, connections=CONNECTIONS))
    finally:
        run.SERVERS[name] = previous


def check(name, nginx, row, *, drain=False, replacement=None):
    row.update(events=[], retired=0)
    with TemporaryDirectory() as root, ExitStack() as stack, ExitStack() as hosts:
        # Stop the origins before the edge, as in the single-build rehearsal.
        new = start(hosts, name, run.SERVERS[name] if replacement is None else replacement)
        old = start(hosts, name, run.SERVERS[name])
        edge = Edge(Path(root), [free_port(), old[0], new[0]], 2)
        edge.start(nginx, stack)
        try:
            asyncio.run(asyncio.wait_for(sequence(edge, row, old[1] if drain else None), timeout=10))
        finally:
            row["log_rows"] = (edge.root / "attempts.log").read_text().count("\n")
    row["drained"] = True
