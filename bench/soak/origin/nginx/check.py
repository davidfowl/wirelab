"""Exercise the private nginx route with the caller's staged C# load application."""
import asyncio
from collections import Counter
from http.client import HTTPConnection
from pathlib import Path
import re
import socket
import time

from bench.rollout.canary import trial
from bench.rollout.receipts.replay import require
from bench.soak import run
from bench.soak.origin import CONNECTIONS, WORKERS, admission, capacity, proxied

TEMPLATE = Path(__file__).with_name("origin.conf.in")
GETS = 20


def attempts(log, count):
    asyncio.run(capacity.logged(log, count))
    lines = log.read_text().splitlines()
    require(len(lines) == count, "missing or extra access log entries")
    return lines


def routes(lines):
    workers, rows = [], []
    for line in lines:
        pid, method, uri, limit, upstream, result, status, elapsed, response = line.split()
        require(pid.isdecimal() and re.fullmatch(r"[0-9]+\.[0-9]{3}", elapsed), "invalid worker or duration")
        require(response == "-" if upstream == "-" else re.fullmatch(r"[0-9]+\.[0-9]{3}", response),
                "invalid upstream duration")
        workers.append(pid)
        rows.append(f"{method} {uri} {limit} {upstream} {result} {status}")
    return workers, rows


def check_capacity(origin, port, log):
    row = dict(free=[], gets=[], checked=0)
    asyncio.run(asyncio.wait_for(capacity.sequence(origin, port, log, row), timeout=10))
    limit = capacity.LIMIT
    require(row["checked"] == limit and row["gets"] == [503, 200] and
            row["free"] == [run.BUDGET - 2 * n for n in (0, limit, limit, limit - 1, limit - 1, 0)],
            "wrong uploads, admission or credit")
    client = HTTPConnection(trial.HOST, port, timeout=2)
    try:
        client.request("GET", "/free", headers={"Host": "wirelab.test", "Connection": "close"})
        reply = client.getresponse()
        row["management"] = reply.status
        reply.read()
        require(reply.status == 404, "management route exposed")
    finally:
        client.close()
    workers, rows = routes(attempts(log, limit + 3))
    passed = f"PASSED 127.0.0.1:{origin} 200 200"
    upload = f"POST /sum {passed}"
    require(rows == ["GET /echo REJECTED - - 503", upload, f"GET /echo {passed}"] +
            [upload] * (limit - 1) + ["GET /free - - - 404"], "wrong admission or upstream attempt")
    split = Counter(pid for pid, request in zip(workers, rows) if request == upload)
    require(len(set(workers)) == len(split) == 2, "expected uploads on both workers")
    return dict(row, split=sorted(split.values()), log_rows=len(rows))


def opens():
    names, values = [line.split()[1:] for line in Path("/proc/net/snmp").read_text().splitlines()
                     if line.startswith("Tcp:")]
    counters = dict(zip(names, values, strict=True))
    return int(counters["ActiveOpens"]), int(counters["PassiveOpens"])


def echo(origin, port, log, *, pinned):
    client = HTTPConnection(trial.HOST, port, timeout=2)
    before = opens()
    try:
        client.connect()
        downstream = client.sock
        for i in range(GETS + 1):
            if i == GETS:
                burst = opens()
                start = time.monotonic_ns()
                time.sleep(.5)  # Twice the configured 250 ms upstream idle timeout.
                idle = time.monotonic_ns() - start
            query = f"?{i}"
            headers = {"Host": "wirelab.test"}
            if pinned:
                headers["X-WireLab-Offer"] = str(i)
            client.request("GET", "/echo" + query, headers=headers)
            reply = client.getresponse()
            require(reply.status == 200 and reply.read() == query.encode() and client.sock is downstream,
                    "wrong echo or changed downstream connection")
        final = opens()
    finally:
        client.close()
    lines = attempts(log, GETS + 1)
    passed = f"GET /echo PASSED 127.0.0.1:{origin} 200 200"
    if pinned:
        require(lines == [f"{i} {passed}" for i in range(GETS + 1)], "wrong pinned attempts")
    else:
        workers, rows = routes(lines)
        require(len(set(workers)) == 1 and rows == [passed] * (GETS + 1), "wrong echo attempts")
    active, passive = (n - b for n, b in zip(burst, before))
    later, accepted = (n - b for n, b in zip(final, burst))
    require(active == passive == (GETS + 1 if pinned else 2), "unexpected TCP opens during echo burst")
    require(later == accepted == 1, "expected one new upstream connection after idle")
    return dict(active=active, passive=passive, after_idle_active=later, after_idle_passive=accepted,
                idle_ms=idle / 1_000_000, log_rows=len(lines))


def check(nginx: Path) -> dict:
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "use tools/netns.py")
    result = {}
    for name in ("capacity", "pinned", "candidate"):
        pinned = name == "pinned"
        template = (proxied.TEMPLATE if pinned else TEMPLATE).read_text()
        with admission.origin_server("C#", WORKERS, run.BUDGET, connections=CONNECTIONS) as (origin, _):
            with trial.edge(nginx, origin, template=template) as (port, _, log):
                result[name] = check_capacity(origin, port, log) if name == "capacity" else \
                    echo(origin, port, log, pinned=pinned)
    return result
