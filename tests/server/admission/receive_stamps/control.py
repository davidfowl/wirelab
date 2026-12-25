"""Separate a delayed client read from a delayed reply on Linux loopback."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import socket
from threading import Event
import time

from tests.library.idle_slots import GET, IDLE_MS
from .stamps import StampedReader, bounds, clock

MS = 1_000_000
HOLD = (IDLE_MS + 50) * MS
TIMEOUT = 5
CASES = ("held-read", "held-response", "split")
REPLY = b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabc"
now = time.monotonic_ns


def hold():
    start = now()
    time.sleep(HOLD / 1e9)
    return start, now()


def delayed_send(server, gate, data):
    if not gate.wait(TIMEOUT):
        raise TimeoutError("client did not reach the read barrier")
    interval = hold()
    server.sendall(data)
    return interval


def exchange(case, client, server):
    # Neither endpoint closes until the full response is checked. No later
    # response or FIN can supply the timestamp of the final successful read.
    raw = StampedReader(client)
    with io.BufferedReader(raw) as reader, server.makefile("rb") as requests:
        before = clock()
        start = now()
        client.sendall(GET)
        if requests.read(len(GET)) != GET:
            raise ValueError("wrong request")
        prefix = None
        data = REPLY
        if case == "held-read":
            server.sendall(REPLY)
            # Observe the complete reply in the receive queue without consuming it.
            if client.recv(len(REPLY), socket.MSG_PEEK) != REPLY:
                raise ValueError("inconclusive: incomplete reply before hold")
            interval = hold()
            begin = now()
            if reader.read(len(data)) != data:
                raise ValueError("wrong delayed reply")
            end = now()
            after = clock()
        else:
            if case == "split":
                server.sendall(REPLY[:-1])
                if reader.read(len(REPLY) - 1) != REPLY[:-1]:
                    raise ValueError("wrong prefix")
                prefix = [raw.last, now()]
                data = REPLY[-1:]
            # Withhold the entire reply or the final body byte. Start the
            # server delay only when the client reaches this read.
            gate = Event()
            with ThreadPoolExecutor(1) as worker:
                pending = worker.submit(delayed_send, server, gate, data)
                begin = now()
                gate.set()
                if reader.read(len(data)) != data:
                    raise ValueError("wrong response suffix")
                end = now()
                after = clock()
                interval = pending.result(timeout=TIMEOUT)
        return dict(case=case, before=before, after=after, start=start, end=end,
                    hold=interval, read=begin, prefix=prefix, packet=raw.last)


def capture(case):
    with socket.socket() as listener:
        listener.settimeout(TIMEOUT)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        with socket.create_connection(listener.getsockname(), TIMEOUT) as client:
            server, _ = listener.accept()
            with server:
                server.settimeout(TIMEOUT)
                return exchange(case, client, server)


def check(row, case):
    start, end, begin = row["start"], row["end"], row["read"]
    held, released = row["hold"]
    if any(type(t) is not int or t < 0 for t in (start, end, begin, held, released)):
        raise ValueError("invalid control timestamp")
    if (row["case"] != case or case not in CASES or
            not start <= held < released <= end or released - held < HOLD):
        raise ValueError("wrong case or missing hold")
    before, after = row["before"], row["after"]
    lo, hi = bounds(before, after, row["packet"], start, end)
    if before[2] > start or after[0] < end:
        raise ValueError("clock samples did not bracket exchange")
    if case == "held-read":
        if not released <= begin <= end or lo > held or begin - hi < IDLE_MS * MS:
            raise ValueError("inconclusive: late read lacks an early receive stamp")
    elif not (start <= begin <= held and hi >= released and lo - held >= IDLE_MS * MS and end - lo < IDLE_MS * MS):
        raise ValueError("inconclusive: expected a late receive and prompt verification")
    if case == "split":
        stamp, finished = row["prefix"]
        _, first_hi = bounds(before, after, stamp, start, finished)
        if not first_hi <= finished <= begin or lo - first_hi < IDLE_MS * MS:
            raise ValueError("inconclusive: final byte not distinguished from prefix")
    elif row["prefix"] is not None:
        raise ValueError("unexpected split")
    print(f"{case}: verified {(end-start)/MS:.3f} ms, "
          f"receive [{(lo-start)/MS:.3f}, {(hi-start)/MS:.3f}] ms, "
          f"receive to verification [{(end-hi)/MS:.3f}, {(end-lo)/MS:.3f}] ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay:
        rows = json.loads(args.replay.read_text())
    else:
        rows = [capture(case) for case in CASES]
        if args.keep:
            with args.keep.open("x") as out:
                print(json.dumps(rows, indent=2), file=out)
    for row, case in zip(rows, CASES, strict=True):
        check(row, case)
