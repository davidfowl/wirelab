"""Use the compiled #294 driver on two launches of each measured .NET build."""
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import random
import select
import socket
import subprocess
import sys
import time

from bench.csharp.cpu.calls import count_calls
from bench.csharp.cpu.runnable.clocks import snapshot, attribute
from bench.library import process_clock
from bench.scale.active.run import resident
from bench.scale.requests.run import line, CASES
from bench.scale.requests.report import check, require
from bench.scale.run import store, SPARE
from conformance.run import child
from tests.interop import port_lock
from .build import ARMS, digest

CASES_USED = ("churn", "short")
DRIVER = "b76a1b181173c5683c366971855374f956979c20988bdd74746768d5bd01710d"


def plan():
    rng = random.Random(295)
    for index in range(1, 7):
        for case in CASES_USED if index % 2 else CASES_USED[::-1]:
            for copy in (1, 2):
                for arm in rng.sample(ARMS, 2):
                    yield index, case, copy, arm


def pins(root, client):
    ids = {"client": digest(client)}
    for arm in ARMS:
        ids[arm] = digest(root / arm / "Http11.dll")
        for file in ("Store.dll", "Store.runtimeconfig.json", "Store.deps.json"):
            value = digest(root / arm / file)
            require(ids.setdefault(file, value) == value, "host mismatch")
    require(ids["client"] == DRIVER and ids["stock"] != ids["first"], "check builds")
    return ids


@contextmanager
def store_process(root, arm, probe):
    with socket.socket() as reserve:
        reserve.bind(("127.0.0.1", 0))
        address = reserve.getsockname()
    port = address[1]
    args = ["dotnet", root / arm / "Store.dll", str(port), str(4 + SPARE)]
    if probe:
        args.append("sample")
    with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                bufsize=0) as proc, proc.stdin:
        for _ in range(200):
            try:
                with socket.create_connection(address, timeout=5):
                    pass
            except ConnectionRefusedError:
                require(proc.poll() is None, "start failed")
                time.sleep(.05)
            else:
                break
        else:
            raise TimeoutError("not listening")
        store(port, bytes(range(3)))
        yield proc, port
        require(proc.poll() is None, "server exit")


def allocated(server):
    server.stdin.write(b"\n")
    return int(line(server, 10))


def measure(server, port, client, case, probe):
    mode, size, count = CASES[case]
    row = dict(case=case, before_kib=resident([server.pid]))
    if probe:
        allocated(server)
    args = [client, str(port), mode, str(size), str(count)]
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as driver:
        try:
            require(line(driver, 60) == "ready\n", "warmup")
            limit = time.monotonic() + 8
            retries = 0
            while sum(t[0] == b"HTTP watch" for t in snapshot(server.pid).values()) < 2:
                if time.monotonic() >= limit:
                    raise TimeoutError("watcher")
                retries += 1
                time.sleep(.005)
            row["watch_retries"] = retries
            row["warm_kib"] = resident([server.pid])
            timer, sender = process_clock(server.pid), process_clock(driver.pid)
            before = snapshot(driver.pid)
            row["watch"] = sum(t[0] == b"HTTP watch" for t in snapshot(server.pid).values())
            samples = []
            if probe == "allocated":
                start = allocated(server)
            with count_calls([server.pid]) if probe == "calls" else nullcontext() as calls:
                client_start, begin = sender(), timer()
                driver.stdin.write("go\n")
                driver.stdin.flush()
                deadline = time.monotonic() + 90
                while not select.select([driver.stdout], [], [], .010)[0]:
                    if time.monotonic() > deadline:
                        raise TimeoutError("driver")
                    samples.append(resident([server.pid]))
                require(driver.stdout.readline() == "done\n", "incomplete")
                spent, dispatch = timer() - begin, sender() - client_start
            if probe == "allocated":
                row["allocated"] = allocated(server) - start
            if calls is not None:
                row["calls"] = calls
            row.update(status="ok", cpu_ns=spent, end_kib=resident([server.pid]), sampled_kib=samples,
                       client=dict(cpu_ns=dispatch, **attribute(driver.pid, before, snapshot(driver.pid), dispatch)),
                       **json.loads(driver.stdout.readline()))
            driver.stdin.close()
            require(driver.wait(timeout=10) == 0, "driver exit")
            check(row)
            return row
        finally:
            if driver.poll() is None:
                driver.kill()
                driver.wait()


def capture(root, client, key):
    ids = pins(root, client)
    probe = key if key in ("allocated", "calls") else None
    for index, case, copy, arm in plan():
        if probe and (index > 1 or probe == "calls" and copy == 2):
            continue
        if not probe and index != int(key):
            continue
        with store_process(root, arm, probe) as (proc, port):
            row = measure(proc, port, client, case, probe)
        require(pins(root, client) == ids, "changed binary")
        print(json.dumps(dict(index=index, copy=copy, arm=arm, ids=ids, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    require(__debug__ and os.environ.get("DOTNET_PROCESSOR_COUNT") == "2", "enable assertions and two CPUs")
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3])
