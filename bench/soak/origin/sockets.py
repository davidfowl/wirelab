"""Observe a single IPv4 origin in the trial's private Linux network namespace."""
from pathlib import Path
import socket
import sys

LISTEN, TIME_WAIT = "0A", "06"
LOOPBACK = int.from_bytes(socket.inet_aton("127.0.0.1"), sys.byteorder)


def snapshot(pid, port, proc=Path("/proc")):
    """Count all socket descriptors, including duplicates, and inspect the origin's TCP endpoint."""
    process = proc / str(pid)
    links = [str(fd.readlink()) for fd in (process / "fd").iterdir()]
    sockets = [link for link in links if link.startswith("socket:[")]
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
                if queued is not None or f"socket:[{fields[9]}]" not in sockets:
                    raise ValueError("expected one listener owned by the origin")
                # Linux reports connections waiting for accept in this column.
                queued = received
            elif state != TIME_WAIT:
                active += 1
                pending_bytes += sent
    if queued is None:
        raise ValueError("origin listener missing")
    return dict(sockets=len(sockets), queued=queued, pending_bytes=pending_bytes, active=active)
