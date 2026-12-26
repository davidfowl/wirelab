"""Compare thread counts without making any requests."""
import argparse
import csv
from pathlib import Path
import socket
import subprocess
import sys
import time

from bench.soak import run
from .....report import require
from .observe import measure, KEYS

HEADER = ["trial", "workers", "threads", "sockets", "duration", "group", "regions", *KEYS]
ORDER = (1, 8, 32, 64, 64, 32, 8, 1)


def sample(binary, workers):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    with subprocess.Popen([str(binary), str(port), str(workers), str(run.BUDGET)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            limit = time.monotonic() + 5
            while time.monotonic() < limit and child.poll() is None:
                if run.holding(child.pid)["threads"] == workers + 3:
                    break
                time.sleep(.01)
            time.sleep(.3)
            before = run.holding(child.pid)
            start, end, totals = measure(child.pid)
            require(before == run.holding(child.pid) and before["threads"] == workers + 3,
                    "unexpected idle threads")
            out, _ = child.communicate(timeout=10)
            require(child.returncode == 0 and out == b"stopped\n", "unclean shutdown")
            return before, end - start, totals
        finally:
            if child.poll() is None:
                child.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve()
    run.SERVERS["Rattle"] = [str(binary)]
    digest = run.require_native()
    require(digest == (Path(__file__).parents[1] / "sha256").read_text().strip(), "wrong binary")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEADER)
    for trial, workers in enumerate(ORDER):
        counts, ns, totals = sample(binary, workers)
        for name, t in sorted(totals.items()):
            writer.writerow([trial, workers, counts["threads"], counts["sockets"], ns, name,
                             t["regions"], *(t[k] for k in KEYS)])
        sys.stdout.flush()
    require(run.require_native() == digest, "changed binary")
