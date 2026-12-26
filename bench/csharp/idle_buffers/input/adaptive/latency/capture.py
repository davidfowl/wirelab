"""Match every verified GET to its own first-read, handler and response clocks."""
import argparse
import gzip
import json
import os
from pathlib import Path
import tempfile

from ....capacity.run import MEASURE, PEERS, WARM, child, sample, send
from ....run import answer
from ...burst import schedule
from .client import build_client


def indexed(lines, width):
    rows = {}
    for line in lines:
        port, n, *data = map(int, line.split())
        if not 0 < port < 65536 or n < 1 or len(data) != width or (port, n) in rows:
            raise ValueError("invalid or duplicate socket turn")
        rows[port, n] = data
    return rows


def join(client, server):
    requests, replies = indexed(client, 4), indexed(server, 4)
    if requests.keys() != replies.keys():
        raise ValueError("unmatched request or response")
    # Only normalized peer groups leave the temporary directory. The
    # ordinal is implicit in each group after the exact match above.
    # Remove the common clock offset and the fastest inbound time
    # together. Only relative gaps survive in the replay archive.
    minimum = min(replies[key][-1] - requests[key][-1] for key in requests)
    peers = {}
    for key in sorted(requests):
        port, n = key
        turns = peers.setdefault(port, [])
        if n != len(turns) + 1:
            raise ValueError("gap in socket sequence")
        gap = replies[key][-1] - requests[key][-1] - minimum
        turns.append(requests[key][:-1] + replies[key][:-1] + [gap])
    return list(peers.values())


def trial(work, kind, cpus):
    app = work / ("stock" if kind == "repeat" else kind) / "publish/Probe.dll"
    with tempfile.TemporaryDirectory() as temp:
        incoming, outgoing = (Path(temp) / name for name in ("client", "server"))
        with child(cpus[2:], "dotnet", app, "3", outgoing) as server:
            port = str(int(answer(server)))
            with child(cpus[:2], work / "load", port, incoming) as client:
                if answer(client).strip() != "ready":
                    raise ValueError("missing warmup")
                sample(server, WARM)
                send(client, "go")
                if int(answer(client)) != MEASURE:
                    raise ValueError("wrong measured count")
                sample(server, WARM + MEASURE)
                send(client, "done")
            sample(server, WARM + MEASURE + PEERS)
            server.stdin.close()
        with incoming.open() as client, outgoing.open() as server:
            return join(client, server)


def run(work, path):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("requires four CPUs and assertions")
    build_client(work)
    print("client", cpus[:2], "server", cpus[2:], flush=True)
    with gzip.open(path, "xt", compresslevel=2) as log:
        for i, group in enumerate(schedule("adaptive"), 1):
            for kind in group:
                print(i, kind, flush=True)
                peers = trial(work, kind, cpus)
                print(json.dumps([i, kind, peers], separators=(",", ":")), file=log, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.work.resolve(), args.output)
