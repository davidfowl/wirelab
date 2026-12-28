"""Pair Linux software transmit and receive timestamps on the same split GET."""
from argparse import ArgumentParser
import gzip
import io
import json
from pathlib import Path
import socket
import subprocess
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission.receive_stamps import stamps
from tests.server.admission.transmit_time import report, run, tx
from . import service, vacancy_gate
from .. import dispatch
from ..gates import require

RX_SOFTWARE = 1 << 3  # Linux SOF_TIMESTAMPING_RX_SOFTWARE
BUSY = idle_slots.busy
ENABLE = tx.enable


def enable(peer):
    ENABLE(peer)
    flags = peer.getsockopt(*tx.STAMP_KEY)
    peer.setsockopt(*tx.STAMP_KEY, flags | RX_SOFTWARE)


def receive(messages, flags):
    require(not flags & (socket.MSG_CTRUNC | socket.MSG_TRUNC) and len(messages) == 1, "truncated or missing RX")
    level, kind, data = messages[0]
    require((level, kind) == tx.STAMP_KEY and len(data) == tx.STAMP.size, "RX format")
    sec, ns, *other = tx.STAMP.unpack(data)
    require(sec > 0 and 0 <= ns < stamps.SECOND and not any(other), "RX clock")
    return sec * stamps.SECOND + ns


class Reader(io.RawIOBase):
    def __init__(self, peer, packets):
        self.peer, self.packets = peer, packets

    def readable(self):
        return True

    def readinto(self, buffer):
        n, messages, flags, _ = self.peer.recvmsg_into([buffer], socket.CMSG_SPACE(tx.STAMP.size))
        if n:
            self.packets.append(receive(messages, flags))
        return n


def observed(port, slots, *, trace, split):
    packets = trace["rx"] = {}
    results = []

    class Client(idle_slots.Client):
        def __init__(self, port):
            super().__init__(port)
            self.reader.close()
            key = self.peer.getsockname()[1]
            require(key not in packets, "duplicate local port")
            packets[key] = []
            self.reader = io.BufferedReader(Reader(self.peer, packets[key]))

        def reply(self):
            packets = self.reader.raw.packets
            before = len(packets)
            result = super().reply()
            require(len(packets) == before + 1, "expected one data read")
            return result

    def measure(*args, **kwargs):
        results.append(BUSY(*args, **kwargs))

    # Keep the original attempt, sendall, reply checks and sleep. The TX
    # observer drains the error queue before the blocking read can spin.
    with patch.object(idle_slots, "Client", Client), patch.object(idle_slots, "busy", measure), \
            patch.object(tx, "enable", enable):
        run.observed(port, slots, trace=trace, split=split)
    result, = results
    return result


PINS = dict(plain=vacancy_gate.FIXED_MAIN, marked="21d0386139919920bf9eb31a09000a3b7b1cf6ecd710e7ca1fac714da5b6e5f3")


def capture(path, binaries, reverse):
    with patch.object(service, "PINS", PINS), patch.object(service, "MARKED", PINS["marked"]), \
            patch.object(idle_slots, "busy", observed):
        service.capture(path, binaries, reverse)


def clocks(row):
    """Require one wall-minus-monotonic offset consistent with every observation."""
    trace = row["trace"]
    before, after = trace["before"], trace["after"]
    lower, upper = stamps.offsets(before, after)
    rx, txs = dict(trace["rx"]), dict(trace["tx"])
    records = []
    require(len(idle_slots.GET) == 37, "GET size")
    marked = row["arm"] == "marked"
    spans = service.correlate(row) if marked else None
    if not marked:
        require(row["marks"] == [], "unexpected marks")

    def take(peer, starts, ends, split, visits=()):
        nonlocal lower, upper
        port = str(peer["port"])
        require(port in txs and port in rx, "socket mismatch")
        times = []
        for i, (start, end, send, receive) in enumerate(zip(
                starts, ends, txs.pop(port), rx.pop(port), strict=True)):
            report.interval(send, (lower, upper), split, i, start, end)
            _, sent = send
            require(type(receive) is int and sent <= receive and before[2] <= start <= end <= after[0],
                    "packet order")
            lower = max(lower, receive - end)
            upper = min(upper, sent - start)
            if visits and i:
                # service.correlate verifies each call through output preparation.
                # Keep those clocks inside the packet interval or reject the join.
                call, queue, head, prepare, _, _, _ = visits[i - 1]
                lower = max(lower, sent - (start + call))
                upper = min(upper, receive - (start + call + queue + head + prepare))
            require(lower <= upper, "no common clock offset")
            records.append((start, sent, receive, end))
            times.append((receive - sent, end - start - (receive - sent)))
        return times

    paths = []
    for i, client in enumerate(trace["clients"]):
        pairs = take(client, client["sends"], [client["replies"][0], *client["verified"]],
                     True, spans[i][1] if marked else ())
        require(len(pairs) == 41, "exchange count")
        paths.append(pairs[1:-1])
        for number, port in client.get("reconnected", []):
            key = str(port)
            require(number == 40 and txs.pop(key, None) == rx.pop(key, None) == [], "replacement traffic")
    waiter = trace["waiter"]
    take(waiter, [waiter["connected"]], [waiter["received"]], False)
    require(not rx and not txs and len(records) == 329, "extra socket or missing round")
    return records, (lower, upper), paths, spans


def verify(records, offsets):
    data = "".join(" ".join(map(str, (*item, *offsets))) + "\n" for item in records)
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                     Path(__file__).with_name("KernelRound.lean")],
                                    input=data, text=True, timeout=45)
    require([tuple(map(int, s.split())) for s in output.splitlines()] ==
            [(r - t, v - a - (r - t)) for a, t, r, v in records], "Lean disagreement")


def analyze(row):
    trace = row["trace"]
    timing = dispatch.path(trace)
    elapsed = timing["elapsed"]
    require(row["passed"] is (elapsed < dispatch.LIMIT) and elapsed == round(row["waiter_ms"] * dispatch.MS),
            "deadline")
    require(min(row[k] for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")) > 0, "missing costs")
    records, offsets, paths, visits = clocks(row)
    verify(records, offsets)
    totals = []
    for client, path in zip(trace["clients"], paths, strict=True):
        attempt = client["sends"][-1] - trace["waiter"]["start"]
        turn, endpoints = map(sum, zip(*path, strict=True))
        totals.append((attempt, turn, endpoints))
    first = min(range(8), key=lambda i: totals[i][0])
    t, turn, endpoints = totals[first]
    require(t + timing["tail"] == elapsed and turn + endpoints == timing["send"] + timing["reply"],
            "path partition")
    lo, hi = offsets
    # The two endpoints share a clock offset. Report lower bounds, each
    # with uncertainty 39 * (hi - lo). Never add both upper bounds.
    earlier = records[41 * first + 1:41 * first + 40]
    pre = sum(tx_time - hi - a for a, tx_time, _, _ in earlier)
    post = sum(v + lo - rx_time for _, _, rx_time, v in earlier)
    width = 39 * (hi - lo)
    require(pre + post + width == endpoints, "endpoint partition")
    result = dict(waiter=elapsed, first=t, turnaround=turn, endpoints=endpoints, excess=timing["excess"],
                  without_turn=min(a - n for a, n, e in totals), without_endpoints=min(a - e for a, n, e in totals),
                  longer_outside=sum(e > n for path in paths for n, e in path), lead=timing["head_start"],
                  pre_tx_low=pre, post_rx_low=post, uncertainty=width)
    if visits:
        service.budgets(visits, trace)
        choices = []
        longer = 0
        for i, (attempt, spans) in enumerate(visits):
            pairs = records[41 * i + 1:41 * i + 40]
            spans = spans[:-1]
            delays = [a + s[0] + lo - sent for (a, sent, _, _), s in zip(pairs, spans, strict=True)]
            longer += sum(delay > s[1] for delay, s in zip(delays, spans, strict=True))
            after = sum(rx - hi - (v - s[4]) for (_, _, rx, v), s in zip(pairs, spans, strict=True))
            queue, read, prepare = map(sum, zip(*(s[1:4] for s in spans), strict=True))
            stages = dict(to_call_low=sum(delays), queue=queue, read=read, prepare=prepare, to_rx_low=after)
            require(min(stages.values()) >= 0 and sum(stages.values()) + width == totals[i][1],
                    "work outside kernel interval")
            if i == first:
                result.update(stages)
            choices.append((attempt - sum(delays), attempt - queue, attempt - read - prepare))
        call, queue, work = map(min, zip(*choices, strict=True))
        result.update(longer_to_call=longer, without_to_call_low=call - width, without_to_call_high=call,
                      without_queue=queue, without_work=work)
    return result



def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for line, (width, arm) in zip(stream, service.order(reverse), strict=True):
            row = json.loads(line)
            require((row["name"], row["arm"], row["sha256"]) == (width, arm, PINS[arm]), "order or build")
            require("failure" not in row, "incomplete trial")
            result = analyze(row)
            failed |= not row["passed"]
            print(json.dumps(dict(name=width, arm=arm, **result, server_cpu_ms=row["server_cpu_ms"],
                                  client_cpu_ms=row["client_cpu_ms"], peak_kib=row["peak_kib"])))
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--capture", type=Path, nargs=2)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
