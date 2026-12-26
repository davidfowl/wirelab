"""Count total managed bytes over 4,096 successive dispatch intervals."""
import csv
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile

from bench.representations.storage.run import configure
from .run import drive, run


def measure(root):
    configure()
    run.PORT = 19739
    run.FIXED_PATHS["retained"] = b"/retained"
    run.CASES["retained"] = b"Content-Length: 3\r\n"
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["round", "case", "build", "n", "allocated_bytes", "signature"])
    for cycle, order in enumerate([("before", "after", "reuse"), ("reuse", "after", "before")]):
        for case in ("small", "fixed", "large_body", "split_body", "echo", "retained"):
            for build in order:
                cmd = ["dotnet", root / build / "meter/Example.dll", str(run.PORT)]
                env = dict(os.environ, DOTNET_TieredCompilation="0")
                with TemporaryFile() as log:
                    with run.server(cmd, run.PORT, env=env, stderr=log):
                        samples, signature = drive(case, 81)
                    log.seek(0)
                    total = int(log.read())
                if len(samples) != 81 * 64 or total <= 0:
                    raise ValueError(case)
                writer.writerow([cycle, case, build, 4096, total, signature])
                sys.stdout.flush()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    measure(Path(sys.argv[1]))
