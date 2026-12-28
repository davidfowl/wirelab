"""Check the same paused upload after different sized request backups."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
from time import process_time_ns

from bench.library import memory, process_clock
from tests.library import slow_bodies as slow
from ..queue_full import hosted, require
from .vacancy_gate import HEAD, RECEIVE, WORKER_BUFFERS


def run(binary, count, *, receive_spare=False, worker_buffers=False):
    digest = WORKER_BUFFERS if worker_buffers else RECEIVE if receive_spare else HEAD
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary")
    with hosted(binary, count, 512) as (proc, port):
        clock = process_clock(proc.pid)
        client, server = process_time_ns(), clock()
        half = slow.half(port)
        large = slow.large(port)
        for size in (511, 512, 513, 0):
            for source in (slow.FIXED, slow.CHUNKED):
                original = source.index(b"\r\n\r\n") + 4
                extra = b"X-Pad: " + b"a" * max(0, size - original - 9) + b"\r\n"
                data = (source[:original-2] + extra + source[original-2:]
                        if size > original else source)
                end = data.index(b"\r\n\r\n") + 4
                require(end == max(original, size), "padding")
                slow.split(port, data + slow.GET, (end-1, end, end+1, end+2, len(data)-1, len(data)+1))
        server, client = clock()-server, process_time_ns()-client
        peak = memory(proc.pid, "status", "VmHWM")
        require(proc.poll() is None and slow.WORKERS == 8, "process")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")
    return dict(watches=count, sha256=digest, half=half, large=large, splits=48,
                server_cpu_ns=server, client_cpu_ns=client, peak_kib=peak)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--worker-buffers", action="store_true")
    variant.add_argument("--receive-spare", action="store_true")
    args = parser.parse_args()
    for n in (1, 2, 4):
        print(json.dumps(run(args.binary.resolve(), n, receive_spare=args.receive_spare,
                             worker_buffers=args.worker_buffers)), flush=True)
