"""Bound when the server resumes relative to the Go write return stamp."""
from argparse import ArgumentParser
import gzip
import json
from pathlib import Path
import os

from bench.csharp.idle_buffers.input.adaptive.latency.capture import indexed
from . import send
from .capture import MEASURE, PEERS, WARM, WINDOWS, launch, order, setting


def pair(client, server):
    requests, replies = indexed(client, 5), indexed(server, 6)
    if not requests or requests.keys() != replies.keys():
        raise ValueError("unmatched requests")
    minimum = min(replies[key][3] - requests[key][3] for key in requests)
    groups = {}
    for key in sorted(requests):
        port, ordinal = key
        turns = groups.setdefault(port, [])
        if ordinal != len(turns) + 1:
            raise ValueError("socket ordinal")
        phase, setup, exchange, sent, written = requests[key]
        head, reply, _, resumed, read, arrival = replies[key]
        gap = resumed - sent - minimum
        turns.append([phase, setup, exchange, written, read, arrival, head, reply, gap])
    return list(groups.values())


def validate(stamps):
    if len(stamps) != 9 or any(type(v) is not int or v < 0 for v in stamps):
        raise ValueError("invalid stamps")
    _, _, exchange, written, _, arrival, head, reply, gap = stamps
    slack = exchange - arrival - head - reply - gap
    if not exchange or written > exchange or slack < 0:
        raise ValueError("non-nested exchange")
    return slack


def windows(peers, counts=(WARM, *([MEASURE] * WINDOWS), PEERS)):
    if len(peers) != counts[-1]:
        raise ValueError("peer count")
    phases = [[] for _ in counts]
    zero = tight = None
    for group in peers:
        last = -1
        for row in group:
            slack = validate(row)
            phase = row[0]
            if not last <= phase <= last + 1 or phase >= len(counts) or last == len(counts) - 1:
                raise ValueError("invalid phase sequence")
            last = phase
            phases[phase].append(row)
            if row[-1] == 0:
                zero = row
            if tight is None or slack < validate(tight):
                tight = row
        if last != len(counts) - 1:
            raise ValueError("missing sweep")
    if zero is None or tuple(map(len, phases)) != counts:
        raise ValueError("normalization or window sizes")
    return zero, tight, phases[1:-1]


def check(work, cpus):
    send.build(work / "control", control=True)
    peers = launch(work, cpus, 4, "control/load", pair)
    _, tight, _ = windows(peers)
    width = validate(tight)
    first, last = peers[0][-1], peers[-1][-1]
    inside = min(first[3], first[-1])
    overrun = last[3] - last[-1] - width
    print(f"Before send {inside / 1e6:.3f} ms, after read {overrun / 1e6:.3f} ms", flush=True)
    if min(inside, overrun) < 20_000_000:
        raise ValueError("failed to locate both 25 ms pauses")


def capture(work, path):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__ or "GOMAXPROCS" in os.environ:
        raise ValueError("requires four CPUs, assertions and default Go scheduling")
    print("client", cpus[:2], "server", cpus[2:], flush=True)
    with setting("default"):
        check(work, cpus)
        with gzip.open(path, "xt", compresslevel=1) as log:
            for number, senders in order():
                print(number, senders, flush=True)
                peers = launch(work, cpus, senders, pair=pair)
                windows(peers)
                print(json.dumps([number, senders, peers], separators=(",", ":")), file=log, flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    capture(args.work.resolve(), args.output)
