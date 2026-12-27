"""Map the two TLC replacement schedules to a deliberately delayed native watcher."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns as now, sleep

from .gap import MS, listener, require, run

PIN = "14cd8573cf05631721c420a2eb7f6ded5f5c940d42ead121416da0e1a8d02a7a"
ORDERS = (True, False, False, True)


def events(log):
    data = os.pread(log.fileno(), 65536, 0)
    return [[tag, *map(int, args)] for tag, *args in
            (line.split() for line in data.decode().split("\n")[:-1]) if tag in "NPTRHJ"]


def trial(binary, during):
    os.sched_setaffinity(0, {1})
    with TemporaryFile() as log, listener(str(binary), output=log) as (proc, port), ExitStack() as stack:
        require(proc.args[-2:] == ["0", "8"], "limits")
        os.sched_setaffinity(0, {0})
        peers, stamps = [], []

        def connect():
            peer = run.Client(port)
            peers.append(peer)
            stack.callback(peer.close)
            return peer

        def enqueue():
            start = now()
            connect().peer.sendall(run.GET)
            stamps.append([start, now()])

        for _ in range(8):
            run.keep(connect().get())
        enqueue()
        enqueue()
        sleep(.130)
        require(peers[0].get().get("Connection", "").lower() == "close", "no handover")
        require(peers[0].reader.read(1) == b"", "no EOF")
        peers[0].close()
        run.keep(peers[8].reply())
        stamps[0].append(now())
        # H follows the first watcher's accept. J precedes its post-refill check.
        marker = "H" if during else "J"
        while True:
            found = [e[1] for e in events(log) if e[0] == marker]
            if found:
                break
            require(now() < stamps[1][0]+run.WINDOW, "missing marker")
            sleep(.001)
        target = found[0] + (75 if during else 10)*MS
        sleep(max(0, target-now())/1e9)
        enqueue()
        for index in (1, 2):
            run.keep(peers[8+index].reply())
            stamps[index].append(now())
        sleep(run.SETTLE)
        closed = [i for i, p in enumerate(peers) if not i or p.closed()]
        reused = []
        for i, peer in enumerate(peers):
            if i not in closed:
                run.keep(peer.get())
                reused.append(i)
        return dict(during=during, sha256=sha256(binary.read_bytes()).hexdigest(),
                    stamps=stamps, scans=events(log), closed=closed, reused=reused)


def check(row, during):
    require(row["sha256"] == PIN and row["during"] is during, "build or order")
    stamps, scans = row["stamps"], row["scans"]
    require(len(stamps) == 3 and all(a < b < c < a+run.WINDOW for a, b, c in stamps), "deadline")
    require(row["closed"] == [0, 1, 2] and row["reused"] == list(range(3, 11)), "reuse")
    expected = "NPTRHJ" + ("TRHJ" if during else "NPTRHJ")
    require("".join(e[0] for e in scans) == expected, "scan sequence")
    notice, probe, turn, retired, hold, resume = scans[:6]
    begin, sent, end = stamps[2]
    require(notice[1]+25*MS <= probe[1] <= turn[1]-25*MS and
            turn[1] <= retired[-1] <= hold[1] <= resume[1]-90*MS, "first refill")
    second = scans[-4]
    require(turn[4:] == [1, 2] and second[4:] == [1, 3] and
            second[1] <= scans[-3][-1] <= scans[-2][1] <= scans[-1][1]-90*MS, "second refill")
    if during:
        require(hold[1] <= begin < sent <= resume[1] and second[1] >= resume[1]+25*MS, "arrival outside pause")
        require(probe[1]+50*MS <= second[1] < begin+50*MS, "no inherited confirmation")
    else:
        require(resume[1] < begin <= scans[6][1] <= scans[7][1]-25*MS and
                scans[7][1]+25*MS <= second[1], "no reset")
    require(second[1] <= end, "reply before decision")
    return (second[1]-begin)/MS


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin CPUs and enable assertions")
    for case in ORDERS:
        sample = trial(Path(sys.argv[1]).resolve()/"overlap_gap_trace/blood", case)
        print(json.dumps(sample, separators=(",", ":")), flush=True)
        check(sample, case)
