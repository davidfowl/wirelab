"""Check actual borrowing, rearm and close on a separate instrumented launch."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import tempfile
from time import sleep

from bench.scale.rattle_watches import full
from bench.scale.rattle_claim_expiry.pins import PINS, require, verify
from .admission import pinned

COUNT = 128


def live(binary, stream):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    cmd = [str(binary), str(port), "8", "1024", "4"]
    env = dict(os.environ, WIRELAB_HELP_TRACE="1")
    with full.run.server(cmd, port, env=env, stderr=stream) as proc, ExitStack() as stack:
        full.run.store(port, full.BODY)
        clients = [stack.enter_context(full.Client(port)) for _ in range(COUNT)]
        for _ in range(3):
            for client in clients:
                client.peer.sendall(full.GET)
            for client in clients:
                full.burst.keep(client.reply())
        last = full.request(b"GET", b"/stored-body", b"Connection: close\r\n")
        for client in clients:
            client.peer.sendall(last)
            client.peer.shutdown(socket.SHUT_WR)
        for client in clients:
            require(client.reply().get("Connection", "").lower() == "close", "final response")
            require(client.reader.read(1) == b"", "EOF")
        sleep(.2)
        require(proc.poll() is None, "process exit")
        return 4 * COUNT


def capture(path, folder, variant):
    binary = folder/variant
    verify({variant: binary})
    require(__debug__ and os.sched_getaffinity(0) == set(range(4)), "CPUs 0-3")
    require("WIRELAB_CLAIM_MS" not in os.environ, "delay")
    row = dict(sha256=PINS[variant])
    with path.open("x") as out, tempfile.TemporaryFile() as stream:
        try:
            row["replies"] = live(binary, stream)
        except (OSError, ValueError, RuntimeError, AssertionError) as error:
            row["failure"] = repr(error)
        stream.seek(0)
        row["events"] = stream.read().decode().splitlines()
        print(json.dumps(row), file=out)
    verify({variant: binary})


def check(row, variant="helper"):
    require("failure" not in row, row.get("failure", "failed"))
    require(row["sha256"] == PINS[variant] and row["replies"] == 4 * COUNT, "replies")
    seen, senders, owners = set(), {}, {}
    totals = dict(sit=0, leave=0)
    for line in row["events"]:
        name, source, target, token, result = line.split()
        source, target, token = map(int, (source, target, token))
        require(name == "visit" and result in totals and source > 0 and target > 0 and source != target, "direction")
        require(owners.setdefault(source, target) == target, "changed target")
        require(senders.setdefault(target, source) == source, "two helpers")
        require((target, token) not in seen, "duplicate token")
        seen.add((target, token))
        totals[result] += 1
    require(len(set(senders) | set(owners)) <= 4, "rooms")
    require(min(totals.values()) > 0, "missing terminal")
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reserve", action="store_true", help="Do not advertise a dual poll as a spare")
    args = parser.parse_args()
    variant = "reserve" if args.reserve else "helper"
    with pinned():
        if args.capture:
            capture(args.path, args.capture.resolve(), variant)
        print(check(json.loads(args.path.read_text()), variant))
