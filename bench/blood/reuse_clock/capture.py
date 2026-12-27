"""Run the two failed workloads unchanged and with client and watcher observations."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
from time import monotonic_ns
from unittest.mock import patch

from tests.server.admission.handover.window.watch import run
from tests.server.admission.handover.window.watch.batch.qualification.parked.trace import capture

ARMS = ("plain", "client", "watch")
CASES = ("crowded", "cost")


def points(block):
    if block not in (0, 1):
        raise ValueError(block)
    for case in CASES:
        for arm in ARMS[::-1] if block else ARMS:
            yield case, arm


def observe(reader, writer, clocks):
    # First reader notification only. A local close may also call feed_eof.
    # Record explicitly when the transport was already closing.
    state = dict(port=writer.get_extra_info("sockname")[1], writes=[], notification=None)
    clocks.append(state)
    peer = writer.get_extra_info("socket")
    write = writer.write

    def sample(data):
        start = monotonic_ns()
        try:
            # Linux tcp_info.tcpi_state is one byte. A sample is neither
            # a promise about the next write nor proof of server receipt.
            value = peer.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 1)[0]
        except OSError as error:
            value = -error.errno
        state["writes"].append([start, monotonic_ns(), value])
        return write(data)

    def wrap(method, kind):
        def notify(*args):
            if state["notification"] is None:
                state["notification"] = [monotonic_ns(), kind, writer.is_closing()]
            return method(*args)
        return notify

    reader.feed_eof = wrap(reader.feed_eof, "eof")
    reader.set_exception = wrap(reader.set_exception, "error")
    writer.write = sample


def observed(binary, case):
    clocks = []
    connect = asyncio.open_connection

    async def open_client(*args, **kwargs):
        reader, writer = await connect(*args, **kwargs)
        observe(reader, writer, clocks)
        return reader, writer

    with patch.object(asyncio, "open_connection", open_client):
        row = capture.sample(binary, case)
    return dict(row, clocks=clocks)


def main(root, block):
    capture.require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0,1 with assertions")
    failed = False
    for case, arm in points(block):
        os.sched_setaffinity(0, {0})
        binary = root/("trace" if arm == "watch" else "ordinary")/"blood"
        row = run.execute(binary, block, case, "wide") if arm == "plain" else observed(binary, case)
        row.update(arm=arm, block=block, case=case, policy="wide",
                   sha256=sha256(binary.read_bytes()).hexdigest())
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not run.passed(case, row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve(), int(sys.argv[2])))
