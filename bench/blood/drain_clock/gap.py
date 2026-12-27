"""An arrival after an empty queue must get fresh confirmation (#303)."""
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns as now, sleep

from ..announced_turn.capture import MS, listener, require, run

IDLE, GAP, CONFIRM, RETURN = 500*MS, 60*MS, 50*MS, 130*MS


def trial(binary, protected=False):
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as log, listener(str(binary), output=log) as (proc, port), ExitStack() as stack:
        require(proc.args[-2:] == ["0", "8"], "wrong limits")
        os.sched_setaffinity(0, {0})
        peers = []

        def connect():
            client = run.Client(port)
            stack.callback(client.close)
            peers.append(client)
            return client

        def closures():
            return [i for i, peer in enumerate(peers) if (i == 0 and released) or peer.closed()]

        def queue():
            begin = now()
            client = connect()
            client.peer.sendall(run.GET)
            stamps.append([begin, now()])
            return client

        for _ in range(8):
            run.keep(connect().get())
        warm = now()
        released = False
        stamps, closed = [], []
        row = dict(warm=warm, stamps=stamps, closed=closed)
        if not protected:
            sleep(IDLE/1e9)
        closed.append(closures())
        pending = [queue()]
        if protected:
            # One volunteer frees a slot. Other owners went idle before
            # that move and one more queued GET still needs a watcher turn.
            pending.append(queue())
            sleep(max(0, warm + RETURN - now())/1e9)
            attempt = now()
            fields = peers[0].get()
            require(fields.get("Connection", "").lower() == "close", "missing final announcement")
            require(peers[0].reader.read(1) == b"", "missing final EOF")
            peers[0].close()
            released = True
            row["handover"] = [attempt, now()]
        for client, stamp in zip(pending, stamps, strict=True):
            run.keep(client.reply())
            stamp.append(now())

        # Keep every newcomer connected while demand goes away.
        sleep(GAP/1e9)
        closed.append(closures())
        run.keep(queue().reply())
        stamps[-1].append(now())
        sleep(run.SETTLE)
        closed.append(closures())
        reused = []
        for i, peer in enumerate(peers):
            if i not in closed[-1]:
                run.keep(peer.get())
                reused.append(i)
        require(proc.poll() is None, "listener exited")
        if protected and Path(binary).parent.name == "overlap_trace":
            log.seek(0)
            row["scans"] = [[tag, *map(int, values)] for tag, *values in
                            (line.decode().split() for line in log) if tag in ("N", "P", "T")]
        return dict(row, reused=reused)


def check(row, protected=False):
    warm, stamps = row["warm"], row["stamps"]
    require(len(stamps) == (3 if protected else 2), "wrong arrivals")
    for begin, sent, verified in stamps:
        require(warm <= begin < sent < verified and verified - begin < run.WINDOW, "admission deadline")
    require(stamps[-2][-1] + GAP <= stamps[-1][0], "missing empty gap")
    # Elapsed client time can expose an early reply. A pass alone cannot
    # establish when the server noticed demand or started confirmation.
    require(stamps[-1][-1] - stamps[-1][0] >= CONFIRM, "early reply after gap")
    before, between, after = row["closed"]
    volunteers = int(protected)
    if protected:
        attempt, ended = row["handover"]
        require(stamps[0][1] <= stamps[1][0] < stamps[1][1] <= warm + RETURN <= attempt < ended
                <= stamps[0][-1] <= stamps[1][-1] and ended - attempt < run.WINDOW, "handover clocks")
        require(0 in between, "volunteer still present")
        if "scans" in row:
            check_scans(row["scans"], stamps, attempt)
    else:
        require(stamps[0][0] >= warm + IDLE and stamps[0][-1] - stamps[0][0] >= CONFIRM, "first arrival")
    require(before == [] and len(between) == volunteers + 1 and between == sorted(set(between))
            and set(between) < set(after), "gap displacement")
    require(len(after) == volunteers + 2 and after == sorted(set(after)) and 0 <= after[0] and after[-1] < 8,
            "wrong original closures")
    require(row["reused"] == [i for i in range(10 + volunteers) if i not in after], "missing survivor or newcomer")


def check_scans(scans, stamps, attempt):
    require([s[0] for s in scans] == list("NPTNPT"), "expected two distinct protected confirmations")
    for offset, (begin, _, verified) in zip((0, 3), stamps[1:], strict=True):
        notice, probe, turn = scans[offset:offset+3]
        _, first, moved, since, generation = notice
        require(attempt <= moved and since <= moved and first >= max(begin, moved + 400*MS, since + 600*MS),
                "unprotected notice")
        require(probe[2:] == notice[2:] and turn[2:] == [moved, since, 1, generation], "changed selection")
        require(first + CONFIRM//2 <= probe[1] and probe[1] + CONFIRM//2 <= turn[1] <= verified,
                "short overlap")
