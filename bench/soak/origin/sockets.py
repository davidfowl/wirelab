"""Observe a single IPv4 origin in the trial's private Linux network namespace."""
from pathlib import Path
import socket
import sys

LISTEN, TIME_WAIT = "0A", "06"
LOOPBACK = int.from_bytes(socket.inet_aton("127.0.0.1"), sys.byteorder)


def validate(listener):
    if (not isinstance(listener, dict) or set(listener) != {"port", "fd", "inode"}
            or any(type(v) is not int for v in listener.values())
            or not 1 <= listener["port"] <= 65535 or listener["fd"] < 0 or listener["inode"] < 1):
        raise ValueError("invalid listener identity")


def recheck(pid, listener, proc=Path("/proc")):
    """A bounded descriptor lookup for timed samples, without walking the TCP table."""
    validate(listener)
    fd = proc / str(pid) / "fd" / str(listener["fd"])
    if str(fd.readlink()) != f"socket:[{listener['inode']}]":
        raise ValueError("origin listener descriptor changed")


def snapshot(pid, port, proc=Path("/proc"), *, socket_fds=None):
    """Count all socket descriptors, including duplicates, and inspect the origin's TCP endpoint."""
    process = proc / str(pid)
    links = {}
    for fd in (process / "fd").iterdir():
        try:
            links[int(fd.name)] = str(fd.readlink())
        except FileNotFoundError:
            pass  # Closed since the folder was listed. recheck() still demands the listener.
    sockets = {fd: link for fd, link in links.items() if link.startswith("socket:[")}
    if socket_fds is not None:
        # Capture exactly the walk that produced the count, before a peer can disappear.
        socket_fds.update({str(fd): int(link[8:-1]) for fd, link in sockets.items()})
    endpoint = f"{LOOPBACK:08X}:{port:04X}"
    queued = None
    active = pending_bytes = 0
    # The table belongs to the network namespace. A closed descriptor can
    # still leave a connection with data in the kernel (#436).
    with (process / "net/tcp").open() as table:
        header = table.readline().split()
        if header[1:6] != ["local_address", "rem_address", "st", "tx_queue", "rx_queue"]:
            raise ValueError("unexpected TCP table")
        for line in table:
            fields = line.split()
            if len(fields) < 10:
                raise ValueError("incomplete TCP row")
            if fields[1] != endpoint:
                continue
            state = fields[3]
            sent, received = (int(value, 16) for value in fields[4].split(":"))
            if state == LISTEN:
                matches = [fd for fd, link in sockets.items() if link == f"socket:[{fields[9]}]"]
                if queued is not None or not matches:
                    raise ValueError("expected one listener owned by the origin")
                listener = dict(port=port, fd=min(matches), inode=int(fields[9]))
                # Linux reports connections waiting for accept in this column.
                queued = received
            elif state != TIME_WAIT:
                active += 1
                pending_bytes += sent
    if queued is None:
        raise ValueError("origin listener missing")
    recheck(pid, listener, proc)
    return dict(sockets=len(sockets), queued=queued, pending_bytes=pending_bytes, active=active, listener=listener)
