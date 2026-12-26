"""Follow the original second socket across an olderFixed.expire rejection."""
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import socket
from tempfile import TemporaryDirectory
from time import monotonic, monotonic_ns
from unittest.mock import patch

from tests.server.shutdown.competition import competition
from ..capture import shutdown, trial
from .build import build

# This observer is for one canned four-byte response and EOF. Bound both
# the archived prefix and the extra receive work after a portable failure.
LIMIT = 1024
MODES = ("none", "input", "write")


class Receipt:
    def __init__(self):
        self.data = bytearray()
        self.log = dict(end="unobserved")

    def record(self, data):
        now = monotonic_ns()
        if data:
            self.log.setdefault("first", now)
            self.log["last"] = now
            self.data.extend(data[:LIMIT - len(self.data)])
            if len(self.data) == LIMIT:
                self.end("limit")
        else:
            self.end("eof")
        return data

    def end(self, reason):
        if "ended" not in self.log:
            self.log.update(end=reason, ended=monotonic_ns())

    def read_from(self, operation, *args):
        try:
            return self.record(operation(*args))
        except OSError as error:
            self.end("timeout" if isinstance(error, TimeoutError) else type(error).__name__)
            raise

    def finish(self, sock, reader, phase, expire):
        # The portable parser remains the only reader until it fails.
        if phase == "trailers":
            self.log["checking"] = monotonic_ns()
            self.reader = reader
            reader = self
        return self.original(sock, reader, phase, expire)

    def read(self, size):
        return self.read_from(self.reader.read, size)

    def readline(self, size):
        return self.read_from(self.reader.readline, size)

    def after_rejection(self, active, cutoff):
        peer, _, phase = active[1]
        sends = peer.events["sends"]
        if phase != "trailers" or len(sends) != 2 or len(sends[1]) != 2 or "ended" in self.log:
            return
        # The makefile in shutdown.schedule is unbuffered. Continue exactly
        # where the portable parser stopped. Do not replay or send anything.
        self.log["diagnostic"] = monotonic_ns()
        try:
            while "ended" not in self.log:
                if not select.select([peer], [], [], max(0, cutoff - monotonic()))[0]:
                    self.end("timeout")
                    break
                self.read_from(peer.recv, LIMIT - len(self.data), socket.MSG_DONTWAIT)
        except (ValueError, OSError) as error:
            self.end(type(error).__name__)

    def capture(self, dll, path, server, mode):
        self.original = shutdown.finish
        with (patch.dict(os.environ, WIRELAB_SECOND_HOLD=mode),
              patch.object(shutdown, "finish", self.finish)):
            row = trial(dll, path, "none", server, after_rejection=self.after_rejection)
        row.update(mode=mode, receipt=dict(self.log, wire=self.data.decode("latin1")))
        return row


def plan():
    # Each control occupies each position once in both placements.
    for block in range(len(MODES)):
        for busy in ((False, True) if block % 2 == 0 else (True, False)):
            for mode in MODES[block:] + MODES[:block]:
                yield block, busy, mode


def main():
    cpu, other = sorted(os.sched_getaffinity(0))[:2]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        dll = build(work)
        hashes = [sha256(f.read_bytes()).hexdigest() for f in (dll, dll.with_name("Http11.dll"))]
        os.sched_setaffinity(0, {cpu})
        for block, busy, mode in plan():
            server = cpu if busy else other
            path = work / f"{block}-{busy}-{mode}.json"
            with competition(busy):
                row = Receipt().capture(dll, path, server, mode)
            print(json.dumps(dict(block=block, busy=busy, cpu=cpu, server=server,
                                  binaries=hashes, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
