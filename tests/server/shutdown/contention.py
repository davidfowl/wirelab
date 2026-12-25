"""Compare shutdown.write.expire with and without one competing runnable task."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.server.shutdown.writer import build, trial


def competing(app):
    # The child inherits the same CPU as the adapter and observer. Use a
    # bounded task, and discard a trial if the competitor ended too soon.
    load = """
import time
end = time.monotonic() + 30
print('ready', flush=True)
while time.monotonic() < end:
    pass
"""
    with subprocess.Popen([sys.executable, "-c", load], stdout=subprocess.PIPE) as worker:
        try:
            if worker.stdout.readline() != b"ready\n":
                raise RuntimeError("competitor did not start")
            result = trial(app, 0)
            if worker.poll() is not None:
                raise RuntimeError("competitor exited before the end of the trial")
            return result
        finally:
            worker.terminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=3)
    args = parser.parse_args()
    if args.pairs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one pair")
    cpu = min(os.sched_getaffinity(0))
    missed = False
    with TemporaryDirectory() as tmp:
        app = build(Path(tmp))
        os.sched_setaffinity(0, {cpu})
        for pair in range(args.pairs):
            for busy in ((False, True) if pair % 2 == 0 else (True, False)):
                row = competing(app) if busy else trial(app, 0)
                print(json.dumps(dict(pair=pair + 1, competing=busy, cpu=cpu, **row)), flush=True)
                missed |= "error" in row["portable"]
    raise SystemExit(int(missed))


if __name__ == "__main__":
    main()
