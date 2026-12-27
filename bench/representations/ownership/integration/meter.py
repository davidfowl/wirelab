"""Compare the two actual DLLs using the dispatch meter and checked socket workloads."""
import csv
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile

from ..dispatch.meter import configure, drive, run

CASES = ("small", "fixed", "large_body", "split_body", "echo", "retained")
ORDERS = (("before", "after"), ("after", "before"))


def measure(root):
    configure()
    run.PORT = 19739
    run.FIXED_PATHS["retained"] = b"/retained"
    run.CASES["retained"] = b"Content-Length: 3\r\n"
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "case", "build", "n", "allocated_bytes", "signature"])
    signatures = {}
    for cycle, order in enumerate(ORDERS):
        for case in CASES:
            for build in order:
                cmd = ["dotnet", root / build / "meter/Example.dll", str(run.PORT)]
                env = dict(os.environ, DOTNET_TieredCompilation="0")
                with TemporaryFile() as log:
                    with run.server(cmd, run.PORT, env=env, stderr=log):
                        samples, signature = drive(case, 81)
                    log.seek(0)
                    total = int(log.read())
                if (len(samples) != 81 * 64 or total <= 0 or not signature or
                        signatures.setdefault(case, signature) != signature):
                    raise ValueError(case)
                writer.writerow([cycle, case, build, 4096, total, signature])
                sys.stdout.flush()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    measure(Path(sys.argv[1]).resolve())
