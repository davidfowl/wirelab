"""Hold the host, library and payload constant. Change only the launch thread."""
import json
import os
from pathlib import Path
import subprocess
import sys
from time import process_time_ns
from unittest.mock import patch

from .. import placement as p
from ..native import capture as native

EXTRA = ["entry", "invoke", "finish"]
FILES = ("Listener.dll", "Listener.runtimeconfig.json", "Listener.deps.json", "Http11.dll")
ORDER = [("delay", "separate")] + [
    ("worker" if arm == "stock" else arm, reader) for arm, reader in p.REPEAT
]


def cycle(child, arm, queued):
    counters = []
    # Same first-response function as the separate reader and the AOT study.
    with native.observe(counters), patch.object(p, "response", native.run.response):
        stamps = p.exchange(child, arm, queued, True)
    return stamps, counters


def measure(folder, point):
    run, (arm, reader) = point
    os.sched_setaffinity(0, p.READERS[reader])
    cmd = ["taskset", "-c", "0,1", "dotnet", folder / "Listener.dll"]
    batches = []
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                          env=dict(os.environ, WIRELAB_CALLER=arm)) as child:
        try:
            for queued in (1, 128):
                warm = [cycle(child, arm, queued) for _ in range(p.WARMUPS)]
                start = process_time_ns()
                measured = [cycle(child, arm, queued) for _ in range(p.CYCLES)]
                cpu = process_time_ns() - start
                row = json.loads(child.stdout.readline())
                if row["queued"] != queued or row["caller"] != arm:
                    raise ValueError("wrong listener mode")
                samples, counters = zip(*measured, strict=True)
                batches.append(dict(row, run=run, arm=arm, reader=reader, server=p.SERVER,
                                    client=sorted(os.sched_getaffinity(0)), clientCpuNs=cpu,
                                    columns=p.COLUMNS + p.BRACKETS + p.PHASES,
                                    warm=warm, samples=samples, counters=counters))
            if child.wait(timeout=15) or child.stdout.read():
                raise ValueError("unexpected listener exit")
        finally:
            if child.poll() is None:
                child.kill()
    return dict(batches=batches)


if __name__ == "__main__":
    with patch.object(p, "PHASES", p.PHASES + EXTRA), patch.object(native, "FILES", FILES):
        native.capture(Path(sys.argv[1]).resolve().parent, False,
                       schedule=lambda _: enumerate(ORDER), measure=measure, timeout=180)
