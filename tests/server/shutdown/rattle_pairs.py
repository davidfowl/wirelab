"""Pair the native mixed-writer shutdown schedule on one Linux CPU."""
import argparse
from contextlib import contextmanager, nullcontext
from decimal import Decimal
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "conformance"))
import shutdown


@contextmanager
def competitor():
    # Inherit the same CPU as the adapter and its observer, for at most 30 s.
    code = """
import time
end = time.monotonic() + 30
print('ready', flush=True)
while time.monotonic() < end:
    pass
"""
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE) as worker:
        try:
            if worker.stdout.readline() != b"ready\n":
                raise RuntimeError("competitor failed to start")
            yield
            if worker.poll() is not None:
                raise RuntimeError("competitor exited during trial")
        finally:
            worker.terminate()


def interval(path):
    # Bound listener only. Measure from syscall entry to syscall entry.
    calls = path.read_text().splitlines()
    def first(how):
        return min(Decimal(line.split()[1]) for line in calls
                   if "shutdown(" in line and f", {how})" in line)
    return float(1000 * (first("SHUT_RDWR") - first("SHUT_RD")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", type=Path, default=ROOT / "src/rattle/bazel-bin/handler_checks")
    parser.add_argument("--pairs", type=int, default=4)
    parser.add_argument("--traces", type=Path, help="new directory for strace output")
    args = parser.parse_args()
    if args.pairs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one pair")
    if args.traces:
        args.traces.mkdir()
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    [case] = [c for c in json.loads(shutdown.CASES.read_text())["cases"]
              if c["id"] == "shutdown.mixed.expire"]
    missed = False
    for pair in range(1, args.pairs + 1):
        for busy in ((False, True) if pair % 2 else (True, False)):
            command = [str(args.adapter), "--shutdown"]
            if args.traces:
                path = args.traces / f"{pair}-{int(busy)}.trace"
                command = ["strace", "--kill-on-exit", "-f", "-qq", "-ttt", "-T",
                           "-e", "trace=shutdown", "-o", str(path), *command]
            with competitor() if busy else nullcontext():
                [row] = shutdown.observe_cases([case], command, 0)
            if args.traces:
                try:
                    row["interrupt_ms"] = interval(path)
                except ValueError as exc:
                    row["trace_error"] = str(exc)
                    missed = True
            print(json.dumps(dict(pair=pair, cpu=cpu, competing=busy, **row)), flush=True)
            missed |= not row["passed"]
    raise SystemExit(int(missed))


if __name__ == "__main__":
    main()
