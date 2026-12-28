"""Apply the existing stalled-write replacement control on the shared store."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
from time import process_time_ns

from bench.library import memory, process_clock
from tests.library import slow_replies as slow
from ..queue_full import hosted, require

PIN = "0476e735e24da5d088a2f425a4ff857da34409a45031808f0db81597469b2fc6"


def run(binary, watches):
    require(__debug__ and slow.WORKERS == 8 and os.sched_getaffinity(0) == {0, 1}, "workload")
    require(sha256(binary.read_bytes()).hexdigest() == PIN, "binary")
    with hosted(binary, watches, 512) as (proc, port):
        with slow.connect(port) as peer:
            slow.exchange(peer, b"PUT", b"/large", slow.LARGE, 201, b"")
            slow.exchange(peer, b"PUT", b"/small", slow.SMALL, 201, b"")
        clock = process_clock(proc.pid)
        client, server = process_time_ns(), clock()
        result = slow.replaced(port)
        server, client = clock() - server, process_time_ns() - client
        peak = memory(proc.pid, "status", "VmHWM")
        require(proc.poll() is None and result == "16 replies through three replacements", "control")
    require(sha256(binary.read_bytes()).hexdigest() == PIN, "binary changed")
    return dict(watches=watches, sha256=PIN, result=result, peak_kib=peak,
                client_cpu_ns=client, server_cpu_ns=server)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    for n in (1, 2, 4):
        print(json.dumps(run(args.binary.resolve(), n)), flush=True)
