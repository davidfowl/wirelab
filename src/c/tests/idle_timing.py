"""Join an eight-slot pressure retirement to the client's next send on Linux."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from tests.interop import server
from tests.library import idle_slots
from tests.library.outcomes import free_port

SOURCE = Path(__file__).resolve().parents[1]
MS = 1_000_000

# Only the test copy records retirements. Sample the same monotonic clock
# as the Python client and print after closing the socket, outside the gap.
OBSERVE = r"""
#include <inttypes.h>
#include <stdio.h>
static void observe(struct wl_listener *l, struct seat *seat, uint64_t scan)
{
    struct sockaddr_in addr;
    socklen_t size = sizeof addr;
    struct timespec t;
    if (getpeername(seat->fd, (struct sockaddr *)&addr, &size) || addr.sin_family != AF_INET)
        abort();
    uint64_t start = seat->idle_since;
    retire(l, seat);
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    fprintf(stderr, "retired %u %" PRIu64 " %" PRIu64 " %" PRIu64 "\n",
            (unsigned)ntohs(addr.sin_port), start, scan,
            (uint64_t)t.tv_sec * 1000000000 + (uint64_t)t.tv_nsec);
}
"""


def build(work, sanitizer):
    core = SOURCE / "core"
    code = (core / "listener.c").read_text()
    at = "static void sweep("
    # There is a separate retirement for parked replies. Observe only the
    # pressure branch that found an empty receive queue.
    branch = "quiet(oldest->fd)) retire(l, oldest);"
    if code.count(at) != 1 or code.count(branch) != 1:
        raise ValueError("review the C pressure observation point")
    copy = work / "observed.c"
    observed = code.replace(at, OBSERVE + at)
    copy.write_text(observed.replace(branch, "quiet(oldest->fd)) observe(l, oldest, now);"))
    flags = ["-std=c17", "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-pthread",
             "-O1", "-g", "-fno-omit-frame-pointer", f"-fsanitize={sanitizer}",
             "-fno-sanitize-recover=all"]
    archive = work / "libwirelab.a"
    subprocess.run([core / "archive.sh", archive, *flags], check=True)
    binary = work / "listener"
    subprocess.run([os.environ.get("CC", "cc"), *flags, "-Icore", "-Ihandlers", copy,
                    "handlers/echo.c", "fixtures/test_listener.c", archive, "-o", binary],
                   cwd=SOURCE, check=True)
    return binary


def run(binary, *, split=False, ordinary=False):
    port = free_port()
    trace = {}
    first = threading.local()

    def delay_once(_peer):
        if not hasattr(first, "paused"):
            first.paused = True
            time.sleep(.6)

    failure = None
    with tempfile.TemporaryFile(mode="w+") as log:
        with server([binary, "--small", str(port)], port, stderr=log) as proc:
            try:
                idle_slots.busy(port, 8, trace=trace, split=split,
                                before_send=None if ordinary else delay_once)
            except AssertionError as error:
                failure = error
            assert proc.poll() is None
        log.seek(0)
        rows = log.read().splitlines()
    if split or (ordinary and not failure):
        if failure:
            raise failure
        assert not rows, rows
        schedule = "split GET" if split else "ordinary busy"
        print(f"All eight clients completed the {schedule} schedule")
        return

    # A missing marker, wrong peer or failed waiter cannot establish a retirement.
    assert failure and len(rows) == 1, (failure, rows)
    tag, peer, start, scan, closed = rows[0].split()
    assert tag == "retired"
    start, scan, closed = int(start), int(scan), int(closed)
    lost, = [c for c in trace["clients"] if "failure" in c]
    number = lost["failure"]["number"]
    assert int(peer) == lost["port"] and number >= 1
    if not ordinary:
        assert number == 1
    assert lost["failure"]["error"] == "AssertionError(b'')"
    assert scan - start >= 250
    assert lost["sends"][number - 1] // MS <= start
    assert lost["replies"][number - 1] <= closed
    assert trace["waiter"]["start"] // MS <= scan <= closed // MS
    assert closed <= trace["waiter"]["received"]
    gap = lost["sends"][number] - closed
    if ordinary:
        # A negative gap cannot tell us whether the send preceded close.
        reply = lost["replies"][number - 1]
        print(f"Follow-up {number}, idle ticks {scan - start}, "
              f"idle ticks at client reply {reply // MS - start}, "
              f"send minus post-close sample {gap / MS:.3f} ms", flush=True)
        raise failure
    assert gap > 0
    print(f"Idle for {scan - start} ticks at sweep, closed at least {gap / MS:.1f} ms before send")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ordinary", action="store_true",
                        help="use the original pauses and propagate every failure")
    parser.add_argument("--sanitize", choices=("address", "undefined", "thread"), default="address")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        binary = build(Path(folder), args.sanitize)
        run(binary, ordinary=args.ordinary)
        if not args.ordinary:
            run(binary, split=True)
