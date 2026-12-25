"""Repeat the ordinary cases on an untouched adapter with identical time limits."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

from tests.server.shutdown.read_origin.run import ROOT, cases, competition, shutdown, wait_ns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", required=True, type=Path)
    args = parser.parse_args()
    project = ROOT / "tests/library/csharp"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=240)
    out = project / "bin/Release/net11.0"
    hashes = {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
              for name in ("Checks.dll", "Http11.dll")}
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    misses = 0
    with args.keep.open("x") as output:
        for phase, pair, busy, timer, delay in cases():
            if timer != 1000 or delay != "none":
                continue
            error, result = None, None
            with competition(busy):
                start = wait_ns()
                try:
                    result = shutdown.schedule(["dotnet", str(out / "Checks.dll"), "--shutdown"],
                                               phase, False, deadline=True)
                except (ValueError, OSError, AssertionError) as ex:
                    error = f"{type(ex).__name__}: {ex}"
                    misses += 1
                waited = wait_ns() - start
            print(json.dumps(dict(phase=phase, pair=pair, busy=busy, cpu=cpu, hashes=hashes,
                                  observer_wait_ns=waited, error=error, result=result)), file=output, flush=True)
            print(phase, busy, error or result, flush=True)
    if misses:
        raise SystemExit(f"{misses} portable failures")


if __name__ == "__main__":
    main()
