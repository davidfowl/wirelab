"""Map this store's own loopback peer descriptors to its epoll registrations."""
import os
from pathlib import Path
from time import monotonic, sleep

from .load import OPEN, require

LISTENER = (1 << 64) - 1
BELL = LISTENER - 1


def peers(root, port, clients):
    # Linux lists TCP sockets by namespace. Restrict to established pairs
    # of this disposable loopback server and this driver's client ports.
    result = {}
    endpoint = f"0100007F:{port:04X}"
    for line in (root / "net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        if fields[1] != endpoint or fields[3] != "01":
            continue
        remote, number = fields[2].split(":")
        if remote == "0100007F" and int(number, 16) in clients:
            result[f"socket:[{fields[9]}]"] = int(number, 16)
    require(len(result) == OPEN, "established connections")
    return result


def registration(root, mapping, width):
    rooms = {}
    for path in (root / "fdinfo").iterdir():
        try:
            lines = path.read_text().splitlines()
        except FileNotFoundError:
            continue
        entries = [line.split() for line in lines if line.startswith("tfd:")]
        if any(int(line[5], 16) == LISTENER for line in entries):
            rooms[int(path.name)] = [line[1] for line in entries if int(line[5], 16) < BELL]
    require(len(rooms) == width, "room count")
    owners = {}
    for index, fd in enumerate(sorted(rooms)):
        for tfd in rooms[fd]:
            try:
                client = mapping.get(os.readlink(root / "fd" / tfd))
            except FileNotFoundError:
                continue
            if client is not None:
                require(client not in owners, "duplicate owner")
                owners[client] = str(index)
    return owners


def observe(pid, port, ports, width):
    root = Path("/proc") / str(pid)
    mapping = peers(root, port, set(ports))
    if not width:
        return "-" * OPEN
    # A socket may still be with a worker. Only complete registration
    # snapshots qualify. Both samples are outside timed work.
    stop = monotonic() + 2
    while True:
        owners = registration(root, mapping, width)
        if len(owners) == OPEN:
            return "".join(owners[p] for p in ports)
        require(monotonic() < stop, f"incomplete ownership: {len(owners)}")
        sleep(.02)
