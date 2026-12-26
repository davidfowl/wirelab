"""Compare the ordinary adapter and the same schedule with .NET timestamps.

Run from a disposable checkout. The trailing command starts a foreground
native Rattle build in src/rattle. A second process builds the Blood adapter.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, monotonic_ns
from unittest.mock import patch

from .capture import shutdown, trial
from .probe import ROOT, build
from .replay import check
from ..mixed import sample


def counters(job):
    # Linux stat fields 14..17, including waited children. A live child
    # compiler's own CPU time can be missing here until its parent joins it.
    if job.poll() is not None:
        return None
    try:
        stat = Path(f"/proc/{job.pid}/stat").read_text().rsplit(")", 1)[1].split()
    except FileNotFoundError:
        return None
    if stat[0] == "Z":
        return None
    return sum(map(int, stat[11:15]))


class ReadClock:
    """Forward the two portable read_writer clock calls and retain their floats."""

    def __init__(self):
        self.stamps = []

    def monotonic(self):
        stamp = monotonic()
        self.stamps.append(stamp)
        return stamp


def measure(app, instrumented, jobs, *, detail=False):
    samples = {}
    read = shutdown.read_writer

    portable = {}

    def ticks():
        return {name: counters(proc) for name, proc in jobs.items()}

    def observe(reader, writer, expire, sent, grace, draining):
        key = str(writer)
        if detail:
            clock = ReadClock()
            entry = portable[key] = dict(origin=sent, stamps=clock.stamps)
            if writer != 1:
                entry["before"] = ticks()
        if writer != 1:
            samples[key] = [sample()]
        try:
            if detail:
                # Change only the module reference for this synchronous call.
                with patch.object(shutdown, "time", clock):
                    return read(reader, writer, expire, sent, grace, draining)
            return read(reader, writer, expire, sent, grace, draining)
        finally:
            if writer != 1:
                samples[key].append(sample())
                if detail:
                    entry["after"] = ticks()

    before = {name: counters(proc) for name, proc in jobs.items()}
    start = monotonic_ns()
    try:
        with patch.object(shutdown, "read_writer", observe):
            if instrumented:
                data = trial(app, "none")
            else:
                verdict = shutdown.schedule(["dotnet", str(app), "--shutdown"], "mixed", True, resume=[2, 3])
                data = dict(verdict=verdict)
    except (ValueError, OSError) as error:
        # Save the portable failure and any completed client samples. The
        # caller prints this row and fails the block, never retries it.
        data = dict(verdict={"error": str(error), "type": type(error).__name__})
        if isinstance(error, (shutdown.WriterMismatch, shutdown.ShortWrite)):
            data["observation"] = error.observation
    end = monotonic_ns()
    after = {name: counters(proc) for name, proc in jobs.items()}
    if detail:
        data["portable"] = portable
    return dict(begin=start, end=end, client=samples, before=before, after=after, **data)


def run(plain, traced, rattle, pairs):
    def block(phase, first, count, jobs):
        for pair in range(first, first + count):
            for instrumented in ((False, True) if pair % 2 else (True, False)):
                app = traced if instrumented else plain
                print(phase, pair, app.name, "trace" if instrumented else "plain", file=sys.stderr)
                row = measure(app, instrumented, jobs, detail=True)
                print(json.dumps(dict(phase=phase, pair=pair, traced=instrumented, **row)), flush=True)
                if None in row["before"].values() or None in row["after"].values():
                    raise RuntimeError("build ended outside the required overlap")
                if "error" in row["verdict"]:
                    raise RuntimeError(row["verdict"]["error"])
                if instrumented:
                    check(row)

    block("before", 1, pairs, {})
    with (subprocess.Popen(rattle, cwd=ROOT / "src/rattle", stdout=sys.stderr) as native,
          subprocess.Popen(["blood", "build", "-o", "checks"], cwd=ROOT / "tests/library/blood",
                           stdout=sys.stderr) as blood):
        block("during", pairs + 1, 2 * pairs, dict(rattle=native, blood=blood))
        for name, proc in (("blood", blood), ("rattle", native)):
            if proc.wait(timeout=1200):
                raise RuntimeError(f"{name} build failed")
    block("after", 3 * pairs + 1, pairs, {})
    print(json.dumps(dict(ticks=os.sysconf("SC_CLK_TCK"), pairs=pairs, builds="completed", clocks="portable-v1")))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=2, help="pairs before and after, twice as many during")
    parser.add_argument("rattle", nargs="+", help="foreground command after --")
    args = parser.parse_args()
    if args.pairs < 1 or os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use positive pairs and DOTNET_PROCESSOR_COUNT=2")
    app = ROOT / "tests/library/csharp"
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=app, check=True, timeout=300, stdout=sys.stderr)
    with TemporaryDirectory() as work:
        run(app / "bin/Release/net11.0/Checks.dll", build(Path(work)), args.rattle, args.pairs)
