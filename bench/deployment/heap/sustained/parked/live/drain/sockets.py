"""Count only the store's TCP sockets at a quiet barrier. Keep no identifiers."""
from collections import Counter
from pathlib import Path
import re

PROC = Path("/proc")


def sample(pid, port):
    root = PROC / str(pid)
    owned = Counter()
    for fd in (root / "fd").iterdir():
        try:
            target = fd.readlink()
        except FileNotFoundError:
            continue  # A runtime descriptor closed after enumeration.
        match = re.fullmatch(r"socket:\[(\d+)\]", str(target))
        if match:
            owned[match[1]] += 1

    # The tables cover the whole network namespace. Match the process's
    # descriptors and the local port, never the client's remote port.
    counts = dict(listening=0, established=0, other=0, duplicates=0)
    for table in ("tcp", "tcp6"):
        try:
            lines = (root / "net" / table).read_text().splitlines()
        except FileNotFoundError:
            if table == "tcp6":
                continue
            raise
        for line in lines[1:]:
            fields = line.split()
            inode = fields[9]
            if inode == "0" or inode not in owned or int(fields[1].split(":")[1], 16) != port:
                continue
            state = {"0A": "listening", "01": "established"}.get(fields[3], "other")
            counts[state] += 1
            counts["duplicates"] += owned.pop(inode) - 1
    return counts


def check(counts, expected):
    if (type(expected) is not int or expected < 0 or
            counts != dict(listening=1, established=expected, other=0, duplicates=0) or
            any(type(n) is not int for n in counts.values())):
        raise ValueError("unexpected store TCP socket counts")
