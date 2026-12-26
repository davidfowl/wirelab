"""Run in a fresh isolated Linux guest with only its private loopback."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess

from ..capture import DIRECT, trial
from .calibrate import measure, validate


def queue():
    [q] = json.loads(subprocess.check_output(["/sbin/tc", "-j", "-s", "qdisc", "show", "dev", "lo"]))
    delay = q["options"]["delay"]
    return dict(kind=q["kind"], root=q["root"], limit=q["options"]["limit"],
                delay_s=delay["delay"], jitter=delay["jitter"], packets=q["packets"], drops=q["drops"])


def main():
    if not __debug__ or socket.if_nameindex() != [(1, "lo")] or not Path("/proc/1/comm").exists():
        raise RuntimeError("requires isolated guest loopback and enabled assertions")
    root = Path.cwd()
    native = hashlib.sha256((root / "rattle").read_bytes()).hexdigest()
    control = measure()
    validate(control, delayed=False)
    # Guest init runs us in its own network namespace. Never configure
    # packet delay on the host running the benchmark.
    if (os.getppid() != 1 or os.uname().machine != "x86_64"
            or "wirelab_trace=1" not in Path("/proc/cmdline").read_text().split()
            or "rootfstype=hostfs" not in Path("/proc/cmdline").read_text().split()):
        raise RuntimeError("expected User Mode Linux guest init")
    subprocess.run(["/sbin/tc", "qdisc", "add", "dev", "lo", "root", "netem", "delay", "10ms"], check=True)
    with gzip.open("packets.jsonl.gz", "xt") as output:
        print(json.dumps(dict(undelayed=control, native=native, kernel=os.uname().release)), file=output)
        for seed in (1, 2):
            for mode, clients in DIRECT:
                before = measure()
                validate(before)
                start = queue()
                data = trial(root, mode, seed, clients)
                end = queue()
                after = measure()
                row = dict(before=before, start=start, trial=data, end=end, after=after)
                print(json.dumps(row, separators=(",", ":")), file=output, flush=True)
                print(seed, clients, data["summary"]["counts"], flush=True)
                validate(after)


if __name__ == "__main__":
    main()
