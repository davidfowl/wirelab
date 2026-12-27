"""Compare three staging lifetimes with the original four checked senders."""
from itertools import permutations
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from bench.library import process_clock
from bench.scale.run import CASES, PATH, SENDERS, store
from tests.interop import server
from ...check import require
from ... import run as profile
from ...run import PORTS, digest, measure

PORT = PORTS["Blood"]
MODES = ("fresh", "visit", "worker")
WORK = ("64 KiB", "3 B")


def schedule():
    for trial, order in enumerate(permutations(MODES), 1):
        for case in WORK if trial % 2 else reversed(WORK):
            for mode in order:
                yield trial, case, mode


def command(binary, mode, workers=8):
    return ["taskset", "-c", "1", binary, str(PORT), str(workers), "512", mode]


def capture(binary, load, trial, case, mode):
    size, connections, warmup, requests = CASES[case]
    args = (PORT, PATH, size, connections, SENDERS, warmup, requests)
    with server(command(binary, mode), PORT) as proc:
        store(PORT, (bytes(range(256)) * (size // 256 + 1))[:size])
        with subprocess.Popen(["taskset", "-c", "4", load, *map(str, args)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                clock = process_clock(client.pid)
                marks = []
                marker = profile.marker

                def stamp(child, expected):
                    marker(child, expected)
                    marks.append(clock())

                with patch.object(profile, "marker", stamp):
                    row = measure(proc, client, [proc.pid], None)
                row["client_ns"] = marks[1] - marks[0]
            finally:
                if client.poll() is None:
                    client.kill()
    require(row["requests"] == requests, "incomplete run")
    return dict(trial=trial, case=case, mode=mode, **row)


if __name__ == "__main__":
    require(__debug__, "enable wire assertions")
    binary, load = (Path(arg).resolve() for arg in sys.argv[1:])
    print(json.dumps(dict(server=digest(binary), load=digest(load))), flush=True)
    for key in schedule():
        print(json.dumps(capture(binary, load, *key)), flush=True)
