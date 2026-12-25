"""Pair the native mixed-writer shutdown schedule on one Linux CPU."""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

from tests.server.shutdown.competition import competition, pairs

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "conformance"))
import shutdown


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
    [case] = [c for c in json.loads(shutdown.CASES.read_text())["cases"]
              if c["id"] == "shutdown.mixed.expire"]
    missed = False
    for cpu, pair, busy in pairs(args.pairs):
        command = [str(args.adapter), "--shutdown"]
        if args.traces:
            path = args.traces / f"{pair}-{int(busy)}.trace"
            command = ["strace", "--kill-on-exit", "-f", "-qq", "-ttt", "-T",
                       "-e", "trace=shutdown", "-o", str(path), *command]
        with competition(busy):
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
