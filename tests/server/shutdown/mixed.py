"""Run one native mixed stop with separate client and server CPU affinity."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

from tests.server.shutdown.competition import competition

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "conformance"))
import shutdown


def sockets(peers):
    """Match Linux server socket inodes at the barrier, never by accept order."""
    table = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    result = {}
    for writer, sock in peers.items():
        local = f"0100007F:{sock.getpeername()[1]:04X}"
        remote = f"0100007F:{sock.getsockname()[1]:04X}"
        [inode] = [row[9] for row in table if row[1:4] == [local, remote, "01"]]
        result[inode] = writer
    if len(result) != 3 or "0" in result:
        raise ValueError("three distinct server sockets required")
    return result


def timeline(lines, peers):
    """Normalize strace -f -r output through the first stop, excluding restart."""
    events = []
    pending = {}
    ns = 0
    for line in lines:
        stamp = re.fullmatch(r"\s*(\d+)\s+(\d+)\.(\d{9}) (.+)", line)
        if not stamp:
            raise ValueError("missing monotonic syscall delta")
        tid, seconds, nanos, call = stamp.groups()
        ns += int(seconds) * 10**9 + int(nanos)
        if call.startswith(("--- ", "+++ ")):
            break
        if call == "<... shutdown resumed>) = 0":
            if tid not in pending:
                raise ValueError("unmatched shutdown completion")
            del pending[tid]
            continue
        match = re.fullmatch(
            r"shutdown\(\d+<TCP:\[(\d+)\]>, SHUT_(RD|WR|RDWR)(\) = 0| <unfinished \.\.\.>)", call)
        if not match or tid in pending:
            raise ValueError("failed or unrecognized socket shutdown")
        inode, how, tail = match.groups()
        if how == "RD" and events:
            break
        writer = peers.get(inode)
        if (how == "RD") != (writer is None):
            raise ValueError("unmatched shutdown socket")
        if tail.startswith(" "):
            pending[tid] = True
        events.append([ns, writer or 0, how])
    if pending or not events or events[0] != [0, 0, "RD"]:
        raise ValueError("incomplete first stop")
    return events


def interruption(events, writer):
    """First shutdown on this peer must be a successful full interruption."""
    for ns, peer, how in events:
        if peer == writer:
            if how != "RDWR":
                raise ValueError("writer already shut down output")
            return ns
    raise ValueError("missing writer interruption")


def sample():
    cpu, queued, _ = map(int, Path("/proc/thread-self/schedstat").read_text().split())
    return time.monotonic_ns(), cpu, queued


def trial(adapter, server_cpu, nice, trace):
    command = ["taskset", "-c", str(server_cpu)]
    if trace:
        trace.touch(exist_ok=False)
        command += ["strace", "--kill-on-exit", "-f", "-qq", "-yy", "--relative-timestamps=ns",
                    "-e", "trace=shutdown", "-o", str(trace)]
    command += [str(adapter), "--shutdown"]
    [case] = [c for c in json.loads(shutdown.CASES.read_text())["cases"]
              if c["id"] == "shutdown.mixed.expire"]
    pause, read = shutdown.pause, shutdown.read_writer
    peers, counters, extra = {}, {}, {}
    ids = {}
    origin = None

    def barrier(proc, sock, reader, phase, index):
        nonlocal origin
        pause(proc, sock, reader, phase, index)
        peers[index] = sock
        if index == 3:
            if trace:
                try:
                    ids.update(sockets(peers))
                except (ValueError, OSError) as error:
                    extra["trace_error"] = str(error)
            # The server and competitor have already started at normal priority.
            os.nice(nice)
            origin = sample()

    def observe(reader, writer, expire, *args):
        if expire:
            return read(reader, writer, expire, *args)
        counters[str(writer)] = marks = []
        def mark():
            marks.append([now - start for now, start in zip(sample(), origin)])
        mark()
        try:
            return read(reader, writer, expire, *args)
        finally:
            mark()

    with patch.object(shutdown, "pause", barrier), patch.object(shutdown, "read_writer", observe):
        [row] = shutdown.observe_cases([case], command, 0)
    if trace and "trace_error" not in extra:
        try:
            events = timeline(trace.read_text().splitlines(), ids)
            extra["events"] = events
            if "writer" in row:
                extra["interrupt_ns"] = interruption(events, row["writer"])
        except (ValueError, OSError) as error:
            extra["trace_error"] = str(error)
    return dict(portable=row, reader_ns=counters, **extra)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", type=Path)
    parser.add_argument("--nice", type=int, choices=range(20), default=0)
    parser.add_argument("--compete", action="store_true")
    parser.add_argument("--trace", type=Path, help="new file for raw Linux strace output")
    args = parser.parse_args()
    cpus = sorted(os.sched_getaffinity(0))
    if len(cpus) < 2 or os.nice(0) or not __debug__:
        parser.error("use at least two CPUs, default priority and assertions")
    client, server = cpus[:2]
    os.sched_setaffinity(0, {client})
    digest = hashlib.sha256(args.adapter.read_bytes()).hexdigest()
    with competition(args.compete):
        row = trial(args.adapter, server, args.nice, args.trace)
    print(json.dumps(dict(sha256=digest, client_cpu=client, server_cpu=server,
                          nice=args.nice, competing=args.compete, **row)))
    return int(not row["portable"]["passed"] or "trace_error" in row)


if __name__ == "__main__":
    sys.exit(main())
