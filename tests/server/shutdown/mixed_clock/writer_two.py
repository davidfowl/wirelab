"""Keep the original mixed-stop verdict and both sides of the clock (#235)."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
import time

from .build_load import measure
from .contended import builder
from .probe import build

LEVELS = (0, 8, 12, 16, 0)
REPEATS = 5


def collect(app, work, cpu):
    os.sched_setaffinity(0, {cpu})
    digest = hashlib.sha256(app.read_bytes()).hexdigest()
    for block, count in enumerate(LEVELS):
        with TemporaryDirectory(dir=work) as home:
            jobs = {}
            try:
                for i in range(count):
                    jobs[str(i)] = builder(Path(home), i)
                if jobs:
                    time.sleep(2)
                for index in range(REPEATS):
                    row = measure(app, True, jobs)
                    yield dict(block=block, index=index, builds=count, sha256=digest, **row)
                    if None in row["before"].values() or None in row["after"].values():
                        raise RuntimeError("compiler load ended during a trial")
            finally:
                for job in jobs.values():
                    try:
                        os.killpg(job.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    job.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu", type=int, required=True)
    args = parser.parse_args()
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use DOTNET_PROCESSOR_COUNT=2")
    failed = False
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        for result in collect(build(folder), folder, args.cpu):
            print(json.dumps(result, separators=(",", ":")), flush=True)
            error = result["verdict"].get("error")
            failed |= error is not None
            print(result["builds"], result["index"], error or "passed", "clock" in result, file=sys.stderr)
    raise SystemExit(int(failed))
