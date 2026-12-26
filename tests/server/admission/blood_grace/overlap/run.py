"""Force an overlap after a rank decision and before its final read."""
import argparse
from contextlib import ExitStack, closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from tests.library.idle_slots import Client, GET
from ...blood_timing import live
from ..run import exchange, project
from .model import ARMS


def schedule():
    for i in range(len(ARMS)):
        for arm in ARMS[i:] + ARMS[:i]:
            yield i + 1, arm


def run(app, path):
    origin = time.monotonic_ns()
    trace = {}
    with live.listener(app, path, trace), ExitStack() as stack:
        def connect():
            return stack.enter_context(closing(Client(live.PORT)))

        group = [connect() for _ in range(5)]
        for c in group:
            c.peer.sendall(GET[:1])
        old = connect()
        old.get()
        first = time.monotonic_ns()
        time.sleep(.025)
        young = connect()
        time.sleep(.015)
        last = connect()
        last.peer.sendall(GET[:1])
        group.extend([old, young, last])
        time.sleep(.015)
        if any(c.closed() for c in group):
            raise ValueError("early close")
        waiter = {"start": time.monotonic_ns()}
        new = connect()
        waiter["connected"] = time.monotonic_ns()
        exchange(new, GET, waiter)
        # Even a second selection just before the first retirement must
        # finish its own half-second pause. Do not issue survivor probes yet.
        time.sleep(.75)
        settled = time.monotonic_ns()
        closed = [i for i, c in enumerate(group, 1) if c.closed()]
        for i, c in enumerate(group, 1):
            if i not in closed:
                c.get(GET if i in (6, 7) else GET[1:])
        ports = [c.peer.getsockname()[1] for c in group + [new]]
    for key in waiter.keys() - {"result"}:
        waiter[key] -= origin
    return dict(first=first-origin, waiter=waiter, settled=settled-origin, closed=closed,
                events=project(path, ports + [trace["ready"]], origin))


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(apps, folder, output):
    with output.open("x") as out:
        print(json.dumps({a: digest(p) for a, p in apps.items()}), file=out)
        for i, arm in schedule():
            binary = digest(apps[arm])
            row = run(apps[arm], folder / f"{i}-{arm}.log")
            print(json.dumps(dict(block=i, arm=arm, binary=binary, **row), separators=(",", ":")),
                  file=out, flush=True)
            print(i, arm, row["closed"], flush=True)


if __name__ == "__main__":
    from .build import build
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    if not __debug__:
        cli.error("wire assertions must be enabled")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        capture({a: build(folder/a, a) for a in ARMS}, folder, args.output)
