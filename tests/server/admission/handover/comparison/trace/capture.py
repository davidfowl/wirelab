"""Join local native listener events to a single run of the comparison client."""
import argparse
import asyncio
import gzip
import json
from pathlib import Path
import tempfile
import time

from .. import run

NS = 1_000_000
DIRECT = (("direct", 9), ("direct", 16))
CASES = (("prompt", 9), ("late", 9), ("cutoff", 9), ("mixed", 9), ("mixed", 16))


def normalize(trace, lines):
    # Only one server address and port per run. Reject repeated local ports
    # within the run instead of guessing which connection an event belongs to.
    start = trace.pop("start")
    peers = {}
    for client in trace["attempts"]:
        peer = None
        for item in client:
            if item["phase"] == "fresh":
                port = item.pop("port", None)
                peer = None
                if port is not None:
                    if not port or port in peers:
                        raise ValueError("ambiguous client port")
                    peer = peers[port] = len(peers) + 1
            for key in item.keys() - {"phase", "result"}:
                item[key] -= start
            item["peer"] = peer
    trace["events"] = []
    for line in lines:
        name, port, stamp = line.split()
        when = int(stamp) - start
        if when >= 0:  # exclude the startup GET
            peer = peers.get(int(port))
            if peer is None:
                raise ValueError("unmatched native peer")
            trace["events"].append((name, peer, when))
    trace["events"].sort(key=lambda e: e[2])


async def controlled(port, mode):
    """Eight incumbent peers, one waiter and a return on the oldest socket."""
    clock = time.monotonic_ns
    connections = []
    attempts = [[] for _ in range(9)]
    trace = dict(start=clock(), attempts=attempts)

    async def send(index, *, late=False, cutoff=False):
        history = attempts[index]
        item = dict(phase="reuse" if history else "fresh", begin=clock())
        history.append(item)
        if item["phase"] == "fresh":
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            item["port"] = writer.get_extra_info("sockname")[1]
            connections.append((reader, writer))
        else:
            reader, writer = connections[index]
        # Use a short intended return. Only the late variant delays dispatch.
        item["due"] = clock() + (10 * NS if index == 0 and len(history) == 2 else 0)
        wait = (item["due"] - clock())/1e9 + (.25 if late else 0)
        if wait > 0:
            await asyncio.sleep(wait)
        item["write"] = clock()
        try:
            writer.write(run.GET)
            item["queued"] = clock()
            await writer.drain()
            item["drained"] = clock()
            result = await asyncio.wait_for(run.receive(reader), .015 if cutoff else 2)
        except TimeoutError:
            if not cutoff:
                raise
            item.update(result="pending", end=clock())
            return
        except ConnectionError:
            result = "empty"
        item.update(result=result, observed=clock(), end=clock())

    try:
        await send(0)
        await asyncio.sleep(.015)
        for i in range(1, 8):
            await send(i)
        if mode == "cutoff":
            await send(8, cutoff=True)
        else:
            await asyncio.gather(send(8), send(0, late=mode == "late"))
        return trace
    finally:
        for _, writer in connections:
            writer.close()


def trial(root, mode, seed, clients):
    trace = {}
    with tempfile.TemporaryFile(mode="w+") as log:
        with run.listener(root, "rattle", 8, output=log) as (pid, port):
            if mode in ("mixed", "direct"):
                delay = 0 if mode == "direct" else run.DELAY
                trace["summary"] = asyncio.run(run.drive(pid, port, clients, 5, seed,
                                                         trace=trace, delay=delay))
            else:
                trace = asyncio.run(controlled(port, mode))
        log.seek(0)
        normalize(trace, log)
    return dict(mode=mode, seed=seed, clients=clients, **trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory with the instrumented rattle executable")
    parser.add_argument("output", type=Path, help="new gzip JSON lines file")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--no-app-delay", action="store_true",
                        help="mixed workloads with no simulated travel, for externally delayed networks")
    args = parser.parse_args()
    cases = DIRECT if args.no_app_delay else CASES
    with gzip.open(args.output, "xt") as out:
        for seed in range(1, args.rounds + 1):
            for mode, clients in cases:
                trace = trial(args.root, mode, seed, clients)
                out.write(json.dumps(trace, separators=(",", ":")) + "\n")
                out.flush()
                print(seed, mode, clients, len(trace["events"]), flush=True)


if __name__ == "__main__":
    main()
