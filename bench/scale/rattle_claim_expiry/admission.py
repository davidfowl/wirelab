"""Exercise a delayed voluntary replacement separately from passive bursts."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import tempfile
from time import monotonic_ns as now, sleep
from unittest.mock import patch

from bench.scale.rattle_watches import full
from .pins import PINS, require, verify

ARMS = ("control", "guard")
STALL = 10_000


def plan():
    for delay in (0, 350, STALL):
        for arm in ARMS:
            yield arm, 1, 1, delay
    for count in (0, 1, 8, 65):
        for arm in ARMS:
            yield arm, 4, count, 0


def events(file):
    result = []
    for line in os.pread(file.fileno(), os.fstat(file.fileno()).st_size, 0).splitlines():
        prefix, room, ns, name, *rest = line.decode().split()
        require(prefix == "room" and len(rest) == 3, "unexpected mark")
        result.append([int(room), int(ns), name, *(None if x == "-" else int(x) for x in rest)])
    return result


def delayed(binary, settings, trace):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    args = [str(binary), str(port), "8", "512", "1"]
    os.sched_setaffinity(0, {1})
    with full.run.server(args, port, env=settings, stderr=trace) as proc, ExitStack() as stack:
        os.sched_setaffinity(0, {0})
        full.run.store(port, full.BODY)
        clock = full.run.process_clock(proc.pid)
        sleep(.300)
        begin = now()
        owners = []
        for i in range(512):
            client = stack.enter_context(full.Client(port))
            full.burst.keep(client.get())
            owners.append(client)
            if i == 0:
                sleep(.020)
        warm = now()
        sleep(1.15)
        require(not any(peer.closed() for peer in owners), "early close")
        before = full.run.resident([proc.pid])
        start, cpu = now(), clock()
        new = stack.enter_context(full.Client(port))
        new.peer.sendall(full.GET)
        sent = now()
        while os.fstat(trace.fileno()).st_size == 0 and now()-sent < 40_000_000:
            sleep(.0001)
        trigger = now()
        final = owners[-1].get()
        require(final.get("Connection", "").lower() == "close", "no volunteer")
        owners[-1].peer.shutdown(socket.SHUT_WR)
        full.burst.keep(new.reply())
        end, cost = now(), clock()-cpu
        sleep(.550)
        after = full.run.resident([proc.pid])
        closed = [i for i, client in enumerate(owners) if client.closed()]
        live = [client for i, client in enumerate(owners) if i not in closed] + [new]
        for client in live:
            full.burst.keep(client.get())
        require(proc.poll() is None, "process exit")
        return dict(warm_ns=warm-begin, idle_ns=start-warm, trigger_ns=trigger-start,
                    stamps=[[0, sent-start, end-start]], server_ns=cost, closed=closed,
                    reused=len(live), pss_kib=[before, after],
                    peak_kib=full.run.memory(proc.pid, "status", "VmHWM"))


def capture(path, folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0,1")
    bins = {name: folder/name for name in ARMS}
    verify(bins)
    server = full.run.server
    with path.open("x") as stream:
        for arm, rooms, waiting, delay in plan():
            row = dict(arm=arm, sha256=PINS[arm], rooms=rooms, slots=512, waiting=waiting, delay_ms=delay)
            env = dict(os.environ, WIRELAB_CLAIM_MS=str(delay))
            with tempfile.TemporaryFile() as trace:
                try:
                    if rooms == 1:
                        row.update(delayed(bins[arm], env, trace))
                    else:
                        def launch(cmd, port):
                            return server(cmd, port, env=env, stderr=trace)
                        with patch.object(full.run, "server", launch):
                            row.update(full.trial(bins[arm], "four", waiting))
                except (ValueError, AssertionError, OSError, RuntimeError) as error:
                    row["failure"] = repr(error)
                row["marks"] = events(trace)
            print(json.dumps(row), file=stream, flush=True)
    verify(bins)


def check(row):
    require("failure" not in row, row.get("failure", "failed"))
    marks = row["marks"]
    times = {}
    high = [0, 0, 0]
    for room, ns, name, line, drains, returning in marks:
        require(room > 0 and ns > 0, "mark")
        times.setdefault(name, []).append(ns)
        if name == "pause":
            require(line is drains is returning is None, "pause")
            continue
        require(returning in (0, 1) and 0 <= line <= 16-returning and 0 <= drains <= 16, "staging")
        high = list(map(max, high, [line, drains, returning]))
    require(len(times.get("held", [])) == row["waiting"], "staged arrivals")
    if row["rooms"] == 4:
        full.sockets(row, 512, row["waiting"])
        require(row["closed"] == list(range(row["waiting"])) and row["reused"] == 512, "ownership")
    else:
        require(row["warm_ns"] > 0 and row["idle_ns"] >= 1_100_000_000, "old peers")
        [[begin, sent, end]] = row["stamps"]
        require(begin == 0 < sent <= row["trigger_ns"] < end < 1_000_000_000, "deadline")
        require(row["server_ns"] > 0 and min(row["pss_kib"]) > 0 and row["peak_kib"] > 0, "cost")
        [held], [claim], [pause] = (times[k] for k in ("held", "claim", "pause"))
        require(held <= claim <= pause, "claim order")
        delay = row["delay_ms"]
        if delay == STALL:
            require("return" not in times, "worker must remain paused")
        else:
            [returned] = times["return"]
            require(returned - pause >= delay * 1_000_000, "delay")
        if delay:
            require(times["expired"][0]//1_000_000 - claim//1_000_000 >= 100, "premature")
            if row["arm"] == "guard":
                require(len(times["expired"]) == len(times["keeper"]) == 1 and high[2] == 1, "credit")
                expire, promote = times["expired"][0], times["keeper"][0]
                require(claim <= expire <= promote, "transfer order")
                credits = {name: (line, drains, charge)
                           for _, _, name, line, drains, charge in marks}
                require(credits["expired"] == credits["keeper"] == (0, 0, 1), "charged replacement")
                require(len(times.get("refund", [])) == int(delay != STALL), "refund")
                if delay != STALL:
                    require(promote <= returned <= times["refund"][0], "late return")
                    require(credits["return"] == (0, 0, 1) and credits["refund"] == (0, 0, 0), "refund")
        require(row["closed"] == [511] and row["reused"] == 512 and "retire" not in times,
                "extra retirement")
    return high


def replay(lines):
    failures = 0
    for line, (arm, rooms, waiting, delay) in zip(lines, plan(), strict=True):
        row = json.loads(line)
        require((row["arm"], row["sha256"], row["rooms"], row["slots"], row["waiting"], row["delay_ms"]) ==
                (arm, PINS[arm], rooms, 512, waiting, delay), "unexpected trial")
        last = max((end-begin for begin, _, end in row.get("stamps", [])), default=0)
        try:
            result = check(row)
        except (KeyError, ValueError) as error:
            failures += 1
            result = str(error)
        print(arm, rooms, waiting, delay, round(last/1e6, 3), row.get("reused"), result)
    return int(failures > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve())
    with args.path.open() as stream:
        raise SystemExit(replay(stream))
