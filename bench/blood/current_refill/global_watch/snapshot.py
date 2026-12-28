"""Describe a failed peer census in a serial demand trial, without retrying it."""
from collections import Counter
from time import monotonic_ns
from unittest.mock import patch

from .demand import rooms, trial as _trial


class _Read:
    """Keep the exact text used by rooms.peers only until that check returns."""

    def __init__(self, root):
        self.root = root

    def __truediv__(self, path):
        if path != "net/tcp":
            return self.root / path
        return self

    def read_text(self):
        self.text = (self.root / "net/tcp").read_text()
        return self.text


def _counts(text, port, clients):
    local = f"0100007F:{port:04X}"
    remotes = {f"0100007F:{number:04X}" for number in clients}
    states = Counter()
    inodes, ports = set(), set()
    for line in text.splitlines()[1:]:
        fields = line.split()
        if fields[1] == local and fields[2] in remotes:
            states[fields[3]] += 1
            if fields[3] == "01":
                inodes.add(fields[9])
                ports.add(fields[2])
    return dict(expected=rooms.OPEN, rows=sum(states.values()), states=dict(states),
                established=states["01"], unique_inodes=len(inodes), unique_ports=len(ports))


def trial(*args, **kwargs):
    """Drop-in for demand.trial. Elapsed time includes startup and warmup.

    This gives only an upper bound on idle age. A missing tuple in a kernel
    table walk alone cannot distinguish a closed socket from a skipped row.
    """
    original = rooms.peers
    phases = iter(("after_warmup", "after_waves"))
    failure = None

    def observe(root, port, clients):
        nonlocal failure
        phase = next(phases)
        reader = _Read(root)
        try:
            return original(reader, port, clients)
        except ValueError as exc:
            if exc.args == ("established connections",):
                elapsed = monotonic_ns() - start
                failure = dict(phase=phase, elapsed_ns=elapsed,
                               **_counts(reader.text, port, clients))
            raise

    with patch.object(rooms, "peers", observe):
        start = monotonic_ns()
        try:
            return _trial(*args, **kwargs)
        except ValueError as exc:
            if failure is None or exc.args != ("established connections",):
                raise
            return dict(failure=repr(exc), snapshot=failure)
