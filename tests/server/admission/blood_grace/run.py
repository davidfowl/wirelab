"""One waiter behind eight Blood workers, with and without a returning client."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import hashlib
from itertools import permutations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from tests.library.idle_slots import Client, GET, SETTLE
from tests.server.admission.blood_timing import live

ARMS = ("stock", "age", "ranked")
CASES = ("return", "quiet", "silent")
MS = 1_000_000
DELAY = 180 * MS


def schedule():
    for block, order in enumerate(permutations(ARMS), 1):
        for case in CASES:
            for arm in order:
                yield block, case, arm


def exchange(client, request, sample):
    sample["attempt"] = time.monotonic_ns()
    try:
        client.peer.sendall(request)
        sample["sent"] = time.monotonic_ns()
        client.reply()
    except (BrokenPipeError, ConnectionResetError):
        sample["result"] = "reset"
    except AssertionError as error:
        if error.args != (b"",):
            raise
        sample["result"] = "eof"
    else:
        sample["result"] = "ok"
    sample["done"] = time.monotonic_ns()


def follow(client, due, sample):
    time.sleep(max(0, due - time.monotonic_ns()) / 1e9)
    exchange(client, GET, sample)


def drive(case, trace, stack):
    clients = []

    def connect():
        c = stack.enter_context(closing(Client(live.PORT)))
        clients.append(c)
        return c

    if case == "silent":
        for _ in range(7):
            connect()
        time.sleep(.1)
        connect()
        time.sleep(.6)
    else:
        for _ in range(5):
            connect().peer.sendall(GET[:1])
        old = connect()
        old.get()
        trace["first"] = time.monotonic_ns()
        time.sleep(.025)
        connect()
        time.sleep(.015)
        connect().peer.sendall(GET[:1])
        time.sleep(.015)
    if any(c.closed() for c in clients):
        raise ValueError("incumbent closed before pressure")
    with ThreadPoolExecutor(max_workers=1) as executor:
        waiter = trace["waiter"] = {"start": time.monotonic_ns()}
        new = connect()
        waiter["connected"] = time.monotonic_ns()
        if case == "return":
            trace["follow"] = {}
            task = executor.submit(follow, old, waiter["start"] + DELAY, trace["follow"])
        exchange(new, GET, waiter)
        if case == "return":
            task.result()
    time.sleep(SETTLE)
    trace["settled"] = time.monotonic_ns()
    trace["closed"] = [i for i, c in enumerate(clients) if c.closed()]
    # Finish the six partial requests and exercise every surviving connection.
    for i, c in enumerate(clients[:-1]):
        if i not in trace["closed"]:
            partial = case != "silent" and i not in (5, 6)
            c.get(GET[1:] if partial else GET)
    return [c.peer.getsockname()[1] for c in clients]


def project(path, ports, origin):
    # Keep worker identities and relative timings. Replace peer ports with
    # positions 1..9, and the startup probe with 10.
    if len(set(ports)) != 10:
        raise ValueError("ambiguous peer identities")
    records = []
    for line in path.read_text().splitlines():
        ns, worker, name, value = line.split()
        value = int(value)
        if name == "accept":
            value = ports.index(value) + 1
        if name in ("selected", "retire"):
            value -= origin
        records.append(f"{int(ns)-origin} {int(worker)} {name} {value}")
    return records


def capture(apps, folder, output):
    hashes = {arm: hashlib.sha256(app.read_bytes()).hexdigest() for arm, app in apps.items()}
    if len(set(hashes.values())) != 3:
        raise ValueError("expected three distinct binaries")
    with output.open("x") as out:
        print(json.dumps(dict(version=2, builds=hashes)), file=out)
        for i, (block, case, arm) in enumerate(schedule()):
            path = folder / f"{i}.log"
            trace = dict(block=block, case=case, arm=arm,
                         binary=hashlib.sha256(apps[arm].read_bytes()).hexdigest())
            origin = time.monotonic_ns()
            with live.listener(apps[arm], path, trace), ExitStack() as stack:
                ports = drive(case, trace, stack)
            trace["events"] = project(path, ports + [trace.pop("ready")], origin)
            for key in ("first", "settled"):
                if key in trace:
                    trace[key] -= origin
            for sample in (trace["waiter"], trace.get("follow", {})):
                for key in sample.keys() - {"result"}:
                    sample[key] -= origin
            print(json.dumps(trace, separators=(",", ":")), file=out, flush=True)
            print(block, case, arm, trace["closed"], trace.get("follow", {}).get("result"), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("enable assertions for wire checks")
    from .build import build
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        capture({arm: build(work / arm, arm) for arm in ARMS}, work, args.output)
