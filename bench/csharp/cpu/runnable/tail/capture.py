"""Join at shutdown by socket and ordinal. Archive normalized durations only."""
import argparse
import json
import lzma
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from bench.csharp.idle_buffers.input.adaptive.latency.capture import join
from ..run import MEASURE, PEERS, SIZE, WARM, WINDOWS, answer, child, sample, send, setting


def order():
    for number in range(1, 7):
        for senders in ((1, 4) if number % 2 else (4, 1)):
            yield number, senders


def launch(work, cpus, senders, binary="load", pair=join):
    with TemporaryDirectory() as temp:
        client_log, server_log = (Path(temp) / name for name in ("client", "server"))
        app = work / "server/publish/Probe.dll"
        with child(cpus[2:], "dotnet", app, str(SIZE), server_log) as server:
            port = str(int(answer(server)))
            with child(cpus[:2], work / binary, port, client_log, str(senders)) as client:
                if answer(client).strip() != "ready":
                    raise ValueError("warmup")
                sample(server, WARM)
                for i in range(1, WINDOWS + 1):
                    send(client, "go")
                    if int(answer(client)) != MEASURE:
                        raise ValueError("window count")
                    sample(server, WARM + i * MEASURE)
                send(client, "done")
            sample(server, WARM + WINDOWS * MEASURE + PEERS)
            server.stdin.close()
        with client_log.open() as requests, server_log.open() as replies:
            return pair(requests, replies)


def capture(work, path):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__ or "GOMAXPROCS" in os.environ:
        raise ValueError("requires four CPUs, assertions and default Go scheduling")
    print("client", cpus[:2], "server", cpus[2:], flush=True)
    with setting("default"), lzma.open(path, "xt", preset=1) as log:
        for number, senders in order():
            print(number, senders, flush=True)
            peers = launch(work, cpus, senders)
            print(json.dumps([number, senders, peers], separators=(",", ":")), file=log, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    capture(args.work.resolve(), args.output)
