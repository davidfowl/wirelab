"""Observe one 512/65 arrival burst without changing the old pass condition."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns
from unittest.mock import patch

from ...capture import burst, require, run
from ...replay import sockets
from .build import ARMS, PIN

SLOTS, WAITING = 512, 65


def child(binary):
    ports, received = [], []

    class Client(run.Client):
        def __init__(self, port):
            super().__init__(port)
            ports.append(self.peer.getsockname()[1])

        def get(self):
            fields = super().get()
            if len(received) < SLOTS:
                received.append(monotonic_ns())
            return fields

    with patch.object(run, "Client", Client):
        row = burst(binary, SLOTS, WAITING)
    print(json.dumps(dict(row, ports=ports, received=received)))


def join(lines, ports, received):
    # The readiness connection has no client ordinal. Each later accept
    # owns a place only until its retirement, so join on both fields.
    require(len(set(ports)) == len(ports) == SLOTS + WAITING, "ambiguous ports")
    indices = {port: i for i, port in enumerate(ports)}
    accepted, idle, turns, retired = {}, {}, [], []
    for line in lines:
        tag, *raw = line.split()
        values = list(map(int, raw))
        if tag == "A":
            place, began, port, _ = values
            key = place, began
            require(key not in accepted, "duplicate accept")
            accepted[key] = indices.get(port, -1)
        elif tag == "I":
            place, began, since, used = values
            owner = accepted[place, began]
            require(0 <= owner < SLOTS and owner not in idle and used == 1, "idle identity")
            require(len(turns) == 1 and not retired, "idle snapshot")
            idle[owner] = [place, began, since, received[owner]]
        elif tag == "T":
            turns.append(values)
        elif tag == "R":
            place, began, since = values
            owner = accepted[place, began]
            require(idle[owner][:3] == values, "changed idle identity")
            retired.append(owner)
        else:
            require(tag == "W", "unknown event")
    require(sorted(accepted.values()) == list(range(-1, SLOTS + WAITING)), "accept coverage")
    require(set(idle) == set(range(SLOTS)) and len(turns) == 1, "missing eligible owner")
    return dict(scan=turns[0], owners=[idle[i] for i in range(SLOTS)], retired=retired)


def original(row):
    try:
        sockets(row, SLOTS, WAITING)
        require(len(row["closed"]) == WAITING and row["reused"] == SLOTS, "extra retirement")
    except ValueError as error:
        return str(error)
    return "pass"


def capture(folder, arm):
    require(arm in ARMS, "arm")
    binary = folder / arm
    digest = sha256(binary.read_bytes()).hexdigest()
    cmd = [sys.executable, "-B", "-m", __spec__.name, binary, "child"]
    result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, timeout=90)
    require(result.returncode == 0, "incomplete trial")
    *lines, last = result.stdout.splitlines()
    row = json.loads(last)
    ports, received = row.pop("ports"), row.pop("received")
    if arm == "plain":
        require(not lines, "unexpected trace")
    else:
        row.update(join(lines, ports, received))
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
    row.update(arm=arm, revision=PIN, sha256=digest, slots=SLOTS, waiting=WAITING)
    return dict(row, original=original(row))


def main(folder, arms):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and pin CPUs 0,1")
    failed = False
    for arm in arms:
        try:
            row = capture(folder, arm)
        except (ValueError, IndexError, KeyError, OSError, subprocess.TimeoutExpired) as error:
            row = dict(arm=arm, original="incomplete", error=str(error))
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= row["original"] != "pass"
    return int(failed)


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve()
    if sys.argv[2:] == ["child"]:
        child(path)
    else:
        sys.exit(main(path, sys.argv[2:] or ARMS))
