"""Measure the same GETs with different ownership and mutex scopes in Blood."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from bench.scale.run import CASES, PATH, SENDERS, command, store
from comparison.boundary.run import PORTS
from tests.interop import server
from ..run import digest, measure

MODES = ("inside", "outside", "direct", "prepared", "store")
CASES_TO_RUN = ("3 B", "64 KiB")
PORT = PORTS["Blood"]


def plan(reverse=False):
    # Each mode occupies each launch position once per size. Reverse
    # order between sizes. Interleave the one-sender control each round.
    for i in range(len(MODES)):
        order = [MODES[(i + offset) % len(MODES)] for offset in (0, 1, 4, 2, 3)]
        if reverse:
            order.reverse()
        for case in CASES_TO_RUN[::(-1 if (i + reverse) % 2 else 1)]:
            for mode in order if case == "3 B" else reversed(order):
                yield i + 1, case, SENDERS, mode
        for mode in ("inside", "outside")[::(-1 if (i + reverse) % 2 else 1)]:
            yield i + 1, "64 KiB", 1, mode


def payload(size):
    return bytes(65 + i % 26 for i in range(size))


def host(args, mode, size, connections):
    binary = args.store if mode == "store" else args.reply
    cmd = command("Blood", [str(binary.resolve()), str(PORT)], None, connections)
    if mode != "store":
        cmd.extend((mode, str(size)))
    return cmd


def capture(args, case, senders, mode):
    size, connections, warmup, requests = CASES[case]
    cmd = host(args, mode, size, connections)
    client_args = (PORT, PATH, size, connections, senders, warmup, requests)
    with server(["taskset", "-c", "0,1", *cmd], PORT) as proc:
        if mode == "store":
            store(PORT, payload(size))
        with subprocess.Popen(["taskset", "-c", "2,3", args.load, *map(str, client_args)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                row = measure(proc, client, [proc.pid], None)
            finally:
                if client.poll() is None:
                    client.kill()
                    client.wait()
    if row["requests"] != requests:
        raise ValueError("incomplete GET batch")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("store", "reply", "load"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if not __debug__ or any(k.startswith("CPUPROFILE") or k == "LD_PRELOAD" for k in os.environ):
        parser.error("run with checks enabled and without profiler overrides")
    os.sched_setaffinity(0, {4})
    print(json.dumps({name: digest(path) for name, path in vars(args).items() if isinstance(path, Path)}), flush=True)
    for trial, case, senders, mode in plan(args.reverse):
        row = capture(args, case, senders, mode)
        print(json.dumps(dict(trial=trial, case=case, senders=senders, mode=mode, **row)), flush=True)


if __name__ == "__main__":
    main()
