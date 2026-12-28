"""Isolate client header parsing in the original eight-owner split workload."""
from argparse import ArgumentParser
from contextlib import ExitStack
import gzip
import http.client as http
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import threading
from time import monotonic_ns, process_time_ns, sleep, thread_time_ns
from unittest.mock import patch

from bench.library import memory, process_clock
from tests.interop import server
from tests.library import idle_slots as idle
from . import eighth, public
from .. import dispatch
from ..gates import require

PARSE = http._parse_header_lines
MODES = ("plain", "timed", "reuse")
ARMS = ("blood", "rattle", "csharp", "1", "2", "4")


def plan(reverse):
    rows = [(arm, mode) for arm in ARMS for mode in MODES]
    return rows[::-1] if reverse else rows


def fields(msg):
    require(type(msg) is http.HTTPMessage, "response class")
    return (tuple(msg.raw_items()), msg.get_all("Content-Length"),
            "Transfer-Encoding" in msg, msg.get("Connection"), msg.get_payload(),
            tuple(type(d) for d in msg.defects))


class Reader:
    def __init__(self, reuse):
        self.local = threading.local()
        self.reuse = reuse
        self.events = []

    def client(self):
        local = self.local

        class Client(idle.Client):
            def __init__(self, port):
                super().__init__(port)
                self.local_port = self.peer.getsockname()[1]

            def reply(self):
                local.port = self.local_port
                return super().reply()

        return Client

    def parse(self, lines, _class=http.HTTPMessage):
        if _class is not http.HTTPMessage:
            return PARSE(lines, _class)
        key = tuple(lines)
        require(all(type(line) is bytes for line in key), "immutable lines")
        start = monotonic_ns()
        cpu = thread_time_ns()
        hit = self.reuse and key == getattr(self.local, "key", None)
        if hit:
            msg = self.local.msg
        else:
            msg = PARSE(lines, _class)
            if self.reuse:
                self.local.key, self.local.msg = key, msg
        spent = thread_time_ns()-cpu
        end = monotonic_ns()
        self.events.append((threading.current_thread(), self.local.port, key, msg, hit, start, end, spent))
        return msg

    def audit(self):
        # The pool has joined. Reparse even misses, including the waiter's.
        dictionary, threads, records = {}, {}, []
        for thread, port, key, msg, hit, a, b, cpu in self.events:
            require(fields(msg) == fields(PARSE(list(key))), "result differs from original")
            block = dictionary.setdefault(key, len(dictionary))
            worker = threads.setdefault(thread, len(threads))
            records.append([worker, port, block, hit, a, b, cpu])
        blocks = [[line.decode("latin-1") for line in key] for key in dictionary]
        return dict(blocks=blocks, records=records)


def trial(app, arm, mode):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    cmd = (["dotnet", str(app), str(port), "0"] if arm == "csharp"
           else [str(app), str(port), "0", "8"])
    reader = Reader(mode == "reuse")
    trace = dict(measure_reuse=True)
    with server(cmd, port) as proc, ExitStack() as stack:
        sleep(.3)
        if mode != "plain":
            stack.enter_context(patch.object(idle, "Client", reader.client()))
            stack.enter_context(patch.object(http, "_parse_header_lines", reader.parse))
        clock = process_clock(proc.pid)
        client, cpu = process_time_ns(), clock()
        elapsed, gap = idle.busy(port, 8, trace=trace, split=True)
        cpu, client = clock()-cpu, process_time_ns()-client
        rss = memory(proc.pid, "status", "VmHWM")
        require(proc.poll() is None, "process exited")
    return dict(trace=trace, passed=elapsed < idle.LIMIT, waiter_ms=elapsed*1000,
                server_ns=cpu, client_ns=client, peak_kib=rss, gap_ms=gap, **reader.audit())


def capture(path, inputs, reverse):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    paths = dict(zip(eighth.PINS, (p.resolve() for p in inputs), strict=True))
    eighth.identify(paths)
    with public.hosts(paths["armed"], eighth.PINS["armed"]) as apps, gzip.open(path, "xt") as out:
        for arm, mode in plan(reverse):
            row = dict(arm=arm, sha256=eighth.PINS.get(arm, eighth.PINS["armed"]), mode=mode)
            try:
                row.update(trial(paths[arm] if arm in paths else apps[arm], arm, mode))
            except (AssertionError, OSError, ValueError, RuntimeError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=out, flush=True)
            print(arm, mode, row.get("waiter_ms"), row.get("failure", ""), flush=True)
    eighth.identify(paths)


def audit_blocks(row):
    blocks = [tuple(line.encode("latin-1") for line in block) for block in row["blocks"]]
    require(len(set(blocks)) == len(blocks), "duplicate block")
    close = []
    for key in blocks:
        require(key and key[-1] in (b"\n", b"\r\n") and all(line.endswith(b"\n") and line.count(b"\n") == 1 and
                line not in (b"\n", b"\r\n") for line in key[:-1]), "terminator")
        msg = http.parse_headers(BytesIO(b"".join(key)))
        require(msg.get_all("Content-Length") == ["12"] and "Transfer-Encoding" not in msg, "framing")
        close.append(msg.get("Connection", "").lower() == "close")
    return close


def paths(row):
    require(idle.LIMIT * 1e9 == dispatch.LIMIT, "changed deadline")
    trace = row["trace"]
    t = trace["waiter"]
    parts = dispatch.path(trace)
    require(round(row["waiter_ms"]*1e6) == parts["elapsed"]
            and row["passed"] is (parts["elapsed"] < dispatch.LIMIT), "deadline")
    require(min(row["server_ns"], row["client_ns"], row["peak_kib"]) > 0, "resources")
    if row["mode"] == "plain":
        require(not row["blocks"] and not row["records"], "unexpected probe")
        return parts, [], 0

    close = audit_blocks(row)
    last, events = {}, {}
    hits = 0
    for thread, port, block, hit, a, b, cpu in row["records"]:
        require(all(type(n) is int for n in (thread, port, block, a, b, cpu))
                and 0 <= thread < 10 and 0 < port < 65536, "record")
        require(0 <= block < len(close) and 0 <= cpu <= b-a, "block or timing")
        require(hit is (row["mode"] == "reuse" and last.get(thread) == block), "hit")
        last[thread] = block
        hits += hit
        events.setdefault(port, []).append((thread, close[block], a, b, cpu))
    require(len(row["records"]) == 329 and len(last) == 10, "coverage")
    require(set(range(len(close))) == {e[2] for e in row["records"]}, "unused block")
    waiter, = events.pop(t["port"])
    require(t["sent"] <= waiter[2] <= waiter[3] <= t["received"], "waiter")
    samples = []
    for client in trace["clients"]:
        initial, *rest = events.pop(client["port"])
        require(initial[0] == 0 and not initial[1] and
                client["sends"][0] <= initial[2] <= initial[3] <= client["replies"][0], "initial")
        require(len(rest) == 40 and len({item[0] for item in rest}) == 1, "thread")
        for i, (_, closing, a, b, cpu) in enumerate(rest):
            require(client["sent"][i] <= a <= b <= client["verified"][i], "parser window")
            require(closing is (i+1 in client.get("announced", [])), "close")
        elapsed = client["sends"][-1] - t["start"]
        wall = sum(b-a for _, _, a, b, _ in rest[:-1])
        spent = sum(e[-1] for e in rest[:-1])
        exchanges = sum(client["verified"][i]-client["sends"][i+1] for i in range(39))
        samples.append((elapsed, exchanges, wall, spent))
    require(not events, "unmatched input")
    return parts, samples, hits


def replay(path, reverse):
    failed = False
    with gzip.open(path, "rt") as stream:
        for r, (arm, mode) in zip(map(json.loads, stream), plan(reverse), strict=True):
            require("failure" not in r and (r["arm"], r["mode"], r["sha256"]) ==
                    (arm, mode, eighth.PINS.get(arm, eighth.PINS["armed"])), "launch")
            parts, samples, hits = paths(r)
            failed |= not r["passed"]
            print(arm, mode, round(parts["elapsed"]/1e6, 3), hits, r["passed"])
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=4, metavar=tuple(eighth.PINS))
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse)
    raise SystemExit(replay(args.path, args.reverse))
