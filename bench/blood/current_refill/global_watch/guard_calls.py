"""Count poll waits and writes on the fixed host across quiet gaps, apart from timing."""
from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
from time import sleep

from tests.library.idle_slots import Client, GET
from . import calls, held_prefix, vacancy_gate
from ..queue_full import batch, hosted, require

PINS = dict(fixed=vacancy_gate.FIXED_MAIN, quiet=vacancy_gate.IDLE_GUARD)
WAITS = ("epoll_wait", "epoll_pwait", "epoll_pwait2")
SENDS = ("sendto", "sendmsg")
ROUNDS = 12


def observe(binary, watches):
    with TemporaryDirectory() as tmp:
        wrapper, output = Path(tmp) / "example", Path(tmp) / "calls"
        command = shlex.join(["strace", "-D", "-f", "-qq", "-c", "-U", "calls,errors,name",
                              "-e", "trace=" + ",".join((*WAITS, *SENDS, "write")), "-o", str(output), str(binary)])
        wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
        wrapper.chmod(0o700)
        checked = 0
        with hosted(wrapper, int(watches), 8) as (proc, port), ExitStack() as stack:
            clients = [stack.enter_context(Client(port)) for _ in range(8)]
            for i in range(ROUNDS + 1):
                if i:
                    sleep(.030)
                data = (GET[1:] if i else GET) + (GET[:1] if i < ROUNDS else b"")
                for client in clients:
                    client.peer.sendall(data)
                for client in clients:
                    batch.keep(client.reply())
                    checked += 1
            require(proc.poll() is None, "server exit")
        for _ in range(200):
            if output.exists() and "total" in output.read_text():
                break
            sleep(.01)
        return dict(checked=checked, calls=calls.summary(output.read_text().splitlines()))


def capture(path, binaries, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    apps = dict(zip(PINS, binaries, strict=True))
    with path.open("x") as stream:
        for n, arm in held_prefix.plan(reverse, PINS):
            binary = apps[arm].resolve()
            require(sha256(binary.read_bytes()).hexdigest() == PINS[arm], "build")
            row = dict(name=arm, watches=n, sha256=PINS[arm])
            try:
                row.update(observe(binary, n))
            except (OSError, AssertionError, ValueError, KeyError) as error:
                row.update(failure=repr(error))
            print(json.dumps(row), file=stream, flush=True)
            require(sha256(binary.read_bytes()).hexdigest() == PINS[arm], "changed build")


def counts(row):
    require("failure" not in row, row.get("failure"))
    data = row["calls"]
    require(data.keys() <= {*WAITS, *SENDS, "write"} and
            all(type(n) is int and n > 0 and errors == 0 for n, errors in data.values()), "unexpected call")
    waits = sum(data[key][0] for key in WAITS if key in data)
    writes = data.get("write", [0])[0]
    sent = sum(data[key][0] for key in SENDS if key in data)
    require(waits > 0 and sent == row["checked"] == 104, "incomplete exchange count")
    return waits, writes


def replay(path, reverse):
    with path.open() as stream:
        for row, (n, arm) in zip(map(json.loads, stream), held_prefix.plan(reverse, PINS), strict=True):
            require((row["name"], row["watches"], row["sha256"]) == (arm, n, PINS[arm]), "order or build")
            print(n, arm, *counts(row))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    replay(args.path, args.reverse)
