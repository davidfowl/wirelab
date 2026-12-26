"""Run the unchanged olderFixed.expire observer and retain both clocks (#277)."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from time import monotonic_ns
from unittest.mock import patch

from tests.server.shutdown.competition import competition
from tests.server.shutdown.writer import shutdown
from .build import build


class Peer:
    """Record sends around the real syscall. Keep the original reader and select."""
    def __init__(self, sock, events):
        self.sock = sock
        self.events = events

    def fileno(self):
        return self.sock.fileno()

    def recv(self, *args):
        return self.sock.recv(*args)

    def sendall(self, data):
        send = [monotonic_ns()]
        self.events["sends"].append(send)
        self.sock.sendall(data)
        send.append(monotonic_ns())


def trial(dll, path, hold, server_cpu, *, arguments=(), after_rejection=None):
    row = dict(hold=hold, peers=[], reports=[])
    barrier, control = shutdown.reader_barrier, shutdown.control_line
    original, finish = shutdown.staggered_result, shutdown.finish

    def connect_readers(proc, connect, kinds):
        def timed():
            sock, reader = connect()
            peer = dict(sends=[])
            row["peers"].append(peer)
            return Peer(sock, peer), reader
        return barrier(proc, timed, kinds)

    def receive(proc, expected, **kwargs):
        line = control(proc, expected, **kwargs)
        row["reports"].append([line.decode("ascii"), monotonic_ns()])
        return line

    def check_socket(sock, reader, phase, expire):
        sock.events["checking"] = monotonic_ns()
        finish(sock, reader, phase, expire)
        sock.events["eof"] = monotonic_ns()
        if hold == "observer" and sock.events is row["peers"][0]:
            # The oldest report and EOF have both arrived. Delay only the
            # observer's own deadline sample. The original assertion still runs.
            time.sleep(.400)
        sock.events["returning"] = monotonic_ns()

    def staggered(proc, active, expire, start, draining, bounds):
        def ns(t):
            return round(t * 1_000_000_000)
        row.update(stop=ns(start), draining=ns(start + draining),
                   earliest=ns(bounds[0]), latest=ns(bounds[1]), younger=ns(bounds[2]))
        try:
            return original(proc, active, expire, start, draining, bounds)
        except (TimeoutError, ValueError, OSError):
            row["rejected"] = monotonic_ns()
            # The portable verdict is final. Keep sockets untouched while
            # collecting any remaining reports before the child gets killed.
            cutoff = start + shutdown.READ_GRACE_MS / 1000 + shutdown.STOP_SLACK
            try:
                for _ in range(len(active) + 1):
                    if receive(proc, "stop dump", deadline=cutoff).startswith(b"stopped "):
                        break
            except (ValueError, OSError):
                pass
            if after_rejection is not None:
                after_rejection(active, cutoff)
            raise

    env = dict(WIRELAB_READER_TRACE=str(path), WIRELAB_HOLD_FIRST=str(int(hold == "server")))
    with (patch.dict(os.environ, env),
          patch.object(shutdown, "reader_barrier", connect_readers),
          patch.object(shutdown, "control_line", receive),
          patch.object(shutdown, "finish", check_socket),
          patch.object(shutdown, "staggered_result", staggered)):
        try:
            command = ["taskset", "-c", str(server_cpu), "dotnet", str(dll), *arguments]
            row["verdict"] = shutdown.schedule(command, "olderFixed", True)
        except (ValueError, OSError) as error:
            row["verdict"] = dict(error=str(error))
    # Teardown can kill a slow child during its diagnostic write. Keep
    # the original verdict even when a partial snapshot cannot be decoded.
    try:
        row["host"] = json.loads(path.read_text()) if path.exists() else None
    except (ValueError, OSError):
        row.update(host=None, trace_error="unreadable snapshot")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--plain", type=Path, metavar="CHECKS_DLL",
                        help="repeat the unmodified schedule without the probe or controls")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("need at least one round")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        dll = args.plain or build(root)
        # Separate observer and server, then share one CPU with and
        # without an extra runnable process. Rotate order across rounds.
        cpus = sorted(os.sched_getaffinity(0))
        if len(cpus) < 2:
            parser.error("need two allowed CPUs")
        cpu, other = cpus[:2]
        os.sched_setaffinity(0, {cpu})
        modes = [(other, False), (cpu, False), (cpu, True)]
        for index in range(args.rounds):
            for server_cpu, busy in modes:
                holds = ("none",) if args.plain else ("none", "observer", "server")
                for hold in holds:
                    path = root / f"{index}-{server_cpu}-{busy}-{hold}.json"
                    with competition(busy):
                        if args.plain:
                            command = ["taskset", "-c", str(server_cpu), "dotnet", str(dll), "--shutdown"]
                            try:
                                result = shutdown.schedule(command, "olderFixed", True)
                            except (ValueError, OSError) as error:
                                result = dict(error=str(error))
                            row = dict(verdict=result)
                        else:
                            row = trial(dll, path, hold, server_cpu)
                    print(json.dumps(dict(cpu=cpu, server_cpu=server_cpu, pair=index + 1,
                                          busy=busy, **row), separators=(",", ":")), flush=True)
            modes = modes[1:] + modes[:1]


if __name__ == "__main__":
    main()
