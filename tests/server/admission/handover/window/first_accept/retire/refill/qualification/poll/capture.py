"""Run the original 8/8 burst. Join client and server observations by local port."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns
from unittest.mock import patch

from ...capture import WINDOW
from ....bursts import burst, require
from ......watch.batch import run
from .build import ARMS


def order(reverse):
    names = (*ARMS, *(a + "_trace" for a in ARMS))
    return names[::-1] if reverse else names


def child(folder, name):
    stamps, ports = [], []
    client = run.Client

    def now():
        value = monotonic_ns()
        stamps.append(value)
        return value

    def connect(port):
        peer = client(port)
        ports.append(peer.peer.getsockname()[1])
        return peer

    with patch.object(run, "now", now), patch.object(run, "Client", connect):
        row = burst(folder, (0, 8, 8, "whole", name))
    if "error" not in row:
        begin, warm, start, *times = stamps
        require((warm-begin, start-warm) == (row["warm_ns"], row["idle_ns"]), "wrong driver start")
        require([t-start for t in times] == [t for a, b, _ in row["stamps"] for t in (a, b)] +
                sorted(end for _, _, end in row["stamps"]), "changed client clocks")
        require(len(set(ports)) == len(ports) == 16, "ambiguous clients")
        row["start"] = start
    print(json.dumps(dict(row, ports=ports)))


def sample(folder, name):
    result = subprocess.check_output([sys.executable, "-B", "-m", __spec__.name, folder, "--child", name],
                                     text=True)
    *lines, last = result.splitlines()
    row = json.loads(last)
    ports = row.pop("ports")
    events = []
    for line in lines:
        tag, *values = line.split()
        fields = list(map(int, values))
        if tag == "A":
            port = fields[2]
            fields[2] = ports.index(port) if port in ports else -1
        events.append([tag, *fields])
    row["events"] = events
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--child")
    args = parser.parse_args()
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "pin to CPUs 0,1 with assertions")
    if args.child:
        child(args.folder, args.child)
    else:
        failed = False
        for name in order(args.reverse):
            row = sample(args.folder, name)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            failed |= ("error" in row or row["closed"] != list(range(8)) or row["reused"] != 8
                       or any(end - start >= WINDOW for start, _, end in row["stamps"]))
        sys.exit(int(failed))
