"""Check duplex progress under a paused upload. Use --trials for Linux process counters."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import select
import socket
import subprocess
import sys
import time

from tests.server.duplex_progress.wire import TIMEOUT, control, drive, paused, trial

from tests.server.duplex.blood.run import closing_exchange, listener

SERVER = Path(__file__).resolve().parent / "bin/progress"


def measure(address, pid, count):
    from bench.library import memory, process_clock

    cpu = process_clock(pid)
    start_cpu = cpu()
    start = time.perf_counter_ns()
    drive(address, count)
    wall_ns = time.perf_counter_ns() - start
    cpu_ns = cpu() - start_cpu
    rss = memory(pid, "smaps_rollup", "Rss")
    assert min(wall_ns, cpu_ns, rss) > 0
    return wall_ns, cpu_ns, rss


def capacity():
    # As in evidence/check-blood-threads.py, RLIMIT_NPROC=64 gives
    # PoolTasks 14 carriers, of which 10 are available to the listener. One of
    # them keeps the quiet connections and each worker takes two.
    # The kernel counts every thread this user runs, so start the server in a
    # user namespace, which has a count of its own. There root cannot enter
    # another user's private folder, as in CI, but root has no limit to share.
    limited = ["prlimit", "--nproc=64:", SERVER]
    own = ["unshare", "--user", "--map-current-user"]
    if subprocess.run([*own, "test", "-x", SERVER], capture_output=True).returncode == 0:
        limited = own + limited

    with subprocess.Popen([*limited, "fits"], stdout=subprocess.PIPE) as proc, ExitStack() as stack:
        stack.callback(proc.kill)
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("limited listener startup")
        address = "127.0.0.1", int(proc.stdout.readline())
        peers = [stack.enter_context(paused(address)) for _ in range(4)]
        for peer, reader in peers:
            peer.sendall(b"b")
            peer.shutdown(socket.SHUT_WR)
            assert reader.read() == b"1\r\nb\r\n0\r\n\r\n"
        control(address, "stop")
        assert proc.wait(timeout=TIMEOUT) == 0 and proc.stdout.read() == b"drained 5 0\n"
    refused = subprocess.run([*limited, "excess"], capture_output=True, timeout=TIMEOUT)
    assert refused.returncode != 0 and b"workers" in refused.stderr, refused


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=0, help="pairs of fresh server processes")
    parser.add_argument("--requests", type=int, default=128, help="measured POSTs per process")
    args = parser.parse_args()
    if not __debug__ or args.trials < 0 or args.requests < 1:
        parser.error("enable assertions, use nonnegative trials and positive request counts")
    if not args.trials:
        # The listener forks a writer for a and uses a standalone write for b.
        with listener([SERVER]) as (proc, address):
            for version in (b"1.0", b"1.1"):
                closing_exchange(address, version)
            control(address, "stop")
            assert proc.wait(timeout=TIMEOUT) == 0 and proc.stdout.read() == b"drained 3 0\n"
        print("Paired and standalone writes followed the framing of each closing response.")
        if sys.platform == "linux":
            capacity()
            print("Four duplex workers and the watch fit ten listener carriers. A fifth worker was refused.")
        trial(SERVER)
        trial(SERVER, held=1)
        trial(SERVER, mode="overlap")
        print("Drained 8 MiB while sending an 8 MiB chunk with a waiting peer.")
        trial(SERVER, mode="blocked")
        print("A second client completed before the blocked write expired without a terminal chunk.")
        trial(SERVER, mode="incomplete")
        print("Early upload EOF cancelled the pending writer before the peer drained the partial chunk.")
        print("Duplex peer progressed. Idle stop drained. Stalled upload cancelled without a terminal chunk.")
    else:
        out = csv.writer(sys.stdout, lineterminator="\n")
        out.writerow(["trial", "paused", "requests", "wall_ns", "cpu_ns", "rss_kib"])
        for index in range(args.trials):
            for held in ((1, 0) if index % 2 else (0, 1)):
                out.writerow([index + 1, held, args.requests, *trial(SERVER, held, count=args.requests, measure=measure)])
                sys.stdout.flush()
