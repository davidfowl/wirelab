"""One ordinary JIT library, both queue orders and both reader controls."""
from itertools import product
import os
from pathlib import Path
import subprocess
import sys

from ..cold import run
from ..native.capture import FILES, capture
from ..native.repeat.build import instrument, prepare_batch
from ..native.repeat.capture import cycle, sample

JIT = tuple(name for name in FILES if name.startswith("jit/"))
PROCESSES = 12


def schedule(smoke=False):
    cells = list(product(("overlap", "separate"), (1, 128), ("plain", "counters")))
    for trial in range(1 if smoke else PROCESSES):
        for reader, first, observer in reversed(cells) if trial % 2 else cells:
            yield trial, reader, first, observer


def plain(proc, queued):
    return run.exchange(proc, queued), None


def measure(folder, point, *, after_batch=None):
    trial, reader, first, observer = point
    row = sample(folder, (trial, reader, "jit"), queues=(first, 129 - first),
                 args=(str(first),), after_batch=after_batch, read=plain if observer == "plain" else cycle)
    if os.sched_getaffinity(0) != set(run.READERS[reader]):
        raise ValueError("reader affinity")
    return dict(row, first=first, observer=observer)


def build(folder, *, changes=()):
    host = prepare_batch(folder)
    instrument(host / "Program.cs", [
        ("new[] { 1, 128 }", 'args[0] == "1" ? new[] { 1, 128 } : new[] { 128, 1 }'),
        *changes,
    ])
    subprocess.run(["dotnet", "publish", "-c", "Release", "--disable-build-servers",
                    "-r", "linux-x64", "--no-self-contained", "--artifacts-path",
                    folder / "artifacts", "-o", folder / "jit"], cwd=host, check=True)


if __name__ == "__main__":
    action, path = sys.argv[1:]
    folder = Path(path).resolve()
    if action == "build":
        build(folder)
    elif action in ("smoke", "run"):
        capture(folder, action == "smoke", schedule=schedule, measure=measure,
                files=JIT, timeout=180)
    else:
        raise SystemExit("expected build|smoke|run folder")
