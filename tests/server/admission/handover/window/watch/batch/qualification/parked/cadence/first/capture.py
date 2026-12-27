"""Same 16-place listener, 16 settled peers, two or three new arrivals, one withheld scan."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import socket
from subprocess import Popen
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, process_time_ns, sleep

from bench.library import memory, process_clock
from tests.interop import port_lock
from tests.library.idle_slots import Client, GET, SETTLE
from tests.server.admission.handover.clock.replay import require

CASES = ((0, 3), (1, 3), (4, 3), (2, 2), (2, 3), (3, 3), (5, 3))
WINDOW = 1_000_000_000


def schedule():
    for block, cases in enumerate((CASES, CASES[::-1])):
        for mode, count in cases:
            yield block, mode, count


def exchange(port, count, pid):
    with ExitStack() as stack:
        def connect():
            started = now()
            client = Client(port)
            stack.callback(client.close)
            return client, [client.peer.getsockname()[1], started]

        owners = []
        for i in range(16):
            client, times = connect()
            require(client.get().get("Connection", "").lower() != "close", "warm announcement")
            owners.append((client, times + [now()]))
            if i == 0:
                sleep(.020)
        sleep(SETTLE)
        require(not any(c.closed() for c, _ in owners), "owner disappeared")
        clock = process_clock(pid)
        before = memory(pid, "smaps_rollup", "Pss")
        newcomers = []
        with selectors.DefaultSelector() as pending:
            start, server, client = now(), clock(), process_time_ns()
            for _ in range(count):
                peer, times = connect()
                peer.peer.sendall(GET)
                times.append(now())
                newcomers.append((peer, times))
                pending.register(peer.peer, selectors.EVENT_READ, (peer, times))
            while pending.get_map():
                ready = pending.select(10)
                require(ready, "burst stalled")
                for key, _ in ready:
                    pending.unregister(key.fileobj)
                    peer, times = key.data
                    announced = peer.reply().get("Connection", "").lower() == "close"
                    times.extend([now(), announced])
                    if announced:
                        # Preserve the failed reuse check. Obey the announcement
                        # so that we can observe any still waiting arrivals.
                        peer.close()
            client, server, elapsed = process_time_ns() - client, clock() - server, now() - start
        sleep(SETTLE)
        closed, reused = [], []
        for peer, times in owners + newcomers:
            if len(times) == 5 and times[-1]:
                continue
            if peer.closed():
                closed.append(times[0])
            else:
                headers = peer.get()
                require(headers.get("Connection", "").lower() != "close", "announced on reuse")
                reused.append(times[0])
        return dict(owners=[times for _, times in owners], arrivals=[times for _, times in newcomers],
                    closed=closed, reused=reused, start=start, elapsed_ns=elapsed, server_ns=server,
                    client_ns=client, pss_kib=[before, memory(pid, "smaps_rollup", "Pss")])


def sample(binary, block, mode, count):
    with socket.socket() as pick:
        pick.bind(("127.0.0.1", 0))
        port = pick.getsockname()[1]
    os.sched_setaffinity(0, {1})
    args = [str(binary), str(port), "0", "16", str(mode)]
    with port_lock(port), TemporaryFile() as output, Popen(args, stdout=output) as process:
        try:
            os.sched_setaffinity(0, {0})
            for _ in range(200):
                try:
                    socket.create_connection(("127.0.0.1", port), 1).close()
                    break
                except ConnectionRefusedError:
                    require(process.poll() is None, "listener failed to start")
                    sleep(.05)
            else:
                raise TimeoutError("no listener")
            sleep(SETTLE)
            row = exchange(port, count, process.pid)
            require(process.poll() is None, "server exited")
        finally:
            process.kill()
            process.wait()
        output.seek(0)
        events = [[kind, *map(int, values)] for kind, *values in (line.decode().split() for line in output)]
    row.update(sha256=sha256(binary.read_bytes()).hexdigest(), events=events, block=block, mode=mode)
    return row


def passed(row):
    arrivals = row["arrivals"]
    return (all(end - begin < WINDOW and not close for _, begin, _, end, close in arrivals)
            and row["closed"] == [p for p, *_ in row["owners"][:len(arrivals)]]
            and len(row["reused"]) == 16)


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin 0,1 with assertions")
    failed = False
    for args in schedule():
        data = sample(Path(sys.argv[1]).resolve(), *args)
        print(json.dumps(data, separators=(",", ":")), flush=True)
        failed |= not passed(data)
    raise SystemExit(int(failed))
