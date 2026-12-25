"""Locate delays in the Linux .NET shutdown.write.expire schedule (#128)."""
import argparse
from functools import partial
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, TemporaryFile
import time
from unittest.mock import patch

from tests.server.shutdown.probe import ROOT, build

sys.path.insert(0, str(ROOT / "conformance"))
import shutdown

LATE = "shutdown exceeded grace and scheduling allowance"
NS_PER_MS = 1_000_000
DELAY_MS = int(shutdown.STOP_SLACK * 1000) + 200
WORKER = ("session_done", "dispose_start", "dispose_end", "released", "exited")
# Callback delivery, the producer's ReportAsync and the client's draining
# observation are concurrent. None is an ordered step in the join path.
PATH = ("received", "arm", "transport_done", "buffer_start", "buffer_end", *WORKER,
        "last_exit", "workers_joined", "joined", "returned", "ready", "reporting", "observed")
SIDE = ("armed", "cancel_callback", "write_observed", "draining")


def record(line, kind, keys):
    name, *fields = line.split()
    data = {key: int(value) for key, value in (pair.split("=") for pair in fields)}
    if name != kind or data.keys() != set(keys) or len(data) != len(fields):
        raise ValueError(f"bad {kind} trace: {line}")
    return data


def recorded(raw):
    header, *workers = raw["lines"]
    keys = (set(PATH + SIDE) - set(WORKER) - {"last_exit", "draining", "observed"})
    trace = record(header, "stop128", keys | {"frequency", "grace"})
    if trace.pop("frequency") != 1_000_000_000:
        raise ValueError("expected .NET nanosecond timestamps")
    grace = trace.pop("grace")
    if grace != 1000 or not 0 < raw["prefix"] < shutdown.LENGTH:
        raise ValueError("expected one second of grace and a truncated response")
    slots = [record(line, "worker", ("port", *WORKER)) for line in workers]
    ports = [slot.pop("port") for slot in slots]
    if (len(slots) != 3 or len(set(ports)) != 3 or min(ports) < 1 or max(ports) > 65535
            or raw["writer_port"] not in ports):
        raise ValueError("expected three distinct peers including the writer")
    writer = ports.index(raw["writer_port"])
    trace.update(slots[writer], last_exit=max(s["exited"] for s in slots),
                 draining=raw["draining"], observed=raw["observed"])
    start = raw["sent"]
    for slot in slots:
        ordered = [trace["received"], *(slot[k] for k in WORKER), trace["workers_joined"]]
        if ordered != sorted(ordered):
            raise ValueError("worker lifecycle out of order")
    if not all(start <= t <= trace["observed"] for t in trace.values()):
        raise ValueError("incompatible clocks or missing stamp")
    ordered = [trace[k] for k in PATH]
    if (ordered != sorted(ordered) or not trace["arm"] <= trace["armed"] <= trace["draining"]
            or not trace["transport_done"] <= trace["write_observed"] <= trace["ready"]
            or not trace["arm"] <= trace["cancel_callback"] <= trace["reporting"]):
        raise ValueError("shutdown observations out of order")
    return trace, grace, writer


def timeline(raw):
    trace, grace, writer = recorded(raw)
    start = raw["sent"]
    # Keep integer nanoseconds until after the deadline comparison. The
    # portable test starts its own clock slightly before our send marker.
    limit = grace * NS_PER_MS + round(shutdown.STOP_SLACK * 1_000_000_000)
    elapsed = {k: t - start for k, t in trace.items()}
    late = next((k for k in PATH if elapsed[k] > limit), None)
    times = {k: round(n / NS_PER_MS, 3) for k, n in elapsed.items()}
    return dict(grace_ms=grace, limit_ms=limit // NS_PER_MS, first_late=late,
                due_ms=[round(times[k] + grace, 3) for k in ("arm", "armed")],
                writer=writer, ms=times)


def trial(app, delay_ms=0, delay_at="report"):
    raw = {}
    signal, control_line = shutdown.signal, shutdown.control_line
    pause, prefix = shutdown.pause, shutdown.body_prefix

    def send(proc, command):
        if command == "stop":
            raw.setdefault("sent", time.monotonic_ns())
        signal(proc, command)

    def read(proc, expected):
        line = control_line(proc, expected)
        if expected == "draining":
            raw["draining"] = time.monotonic_ns()
        elif expected == "stopped TimedOut 0":
            raw["observed"] = time.monotonic_ns()
        return line

    def identify(proc, sock, reader, phase, index):
        raw["writer_port"] = sock.getsockname()[1]
        return pause(proc, sock, reader, phase, index)

    def count(reader, expire):
        raw["prefix"] = prefix(reader, expire)
        return raw["prefix"]

    # Keep the portable oracle, including the prefix, zero successors,
    # independent elapsed time and original scheduling allowance.
    with (TemporaryFile(mode="w+") as log,
          patch.object(shutdown, "child", partial(shutdown.child, stderr=log)),
          patch.object(shutdown, "pause", identify), patch.object(shutdown, "body_prefix", count),
          patch.object(shutdown, "signal", send), patch.object(shutdown, "control_line", read)):
        try:
            report = shutdown.schedule(["dotnet", str(app), str(delay_ms), delay_at], "write", True)
        except TimeoutError as error:
            if not str(error).startswith(LATE):
                raise
            report = {"error": str(error)}
        log.seek(0)
        raw["lines"] = log.read().splitlines()
    return dict(delay_ms=delay_ms, delay_at=delay_at, **timeline(raw), portable=report, raw=raw)


def check(row):
    if any(row[key] != value for key, value in timeline(row["raw"]).items()):
        raise ValueError("summary disagrees with trace")
    error = row["portable"].get("error")
    if error is not None:
        match = re.fullmatch(rf"{LATE} of (\d+) ms \(draining after \d+\.\d ms, stopped after (\d+\.\d) ms\)", error)
        if (not match or int(match[1]) != row["limit_ms"] or "restart" in row["portable"]
                or float(match[2]) < max(row["limit_ms"], row["ms"]["observed"] - 0.051)):
            raise ValueError("unexpected failure")
    if row["delay_ms"]:
        begin, end = {"report": ("ready", "reporting"), "release": ("dispose_end", "released")}[row["delay_at"]]
        # A delay label by itself is insufficient. Allow the same early
        # timer tolerance as the portable expiration check.
        duration = row["ms"][end] - row["ms"][begin]
        if (not error or row["first_late"] != end or row["delay_ms"] != DELAY_MS
                or duration < DELAY_MS - 50):
            raise ValueError(f"control did not isolate delay ending at {end}")
    elif error:
        return False
    else:
        # The portable stopwatch encloses the trace interval. Its stop
        # time is rounded to tenths of a millisecond.
        stop = row["portable"].get("stop_ms")
        minimum = max(row["grace_ms"] - 50, row["ms"]["observed"] - 0.051)
        if (row["first_late"] or row["portable"].get("restart") is not True
                or not isinstance(stop, (int, float)) or not minimum <= stop <= row["limit_ms"]):
            raise ValueError("expected timely stop and restart")
    return True


def prove(rows, work):
    if not rows:
        raise ValueError("missing traces")
    shutil.copy(ROOT / "lean/StopPhases.lean", work)
    replay = ["import StopPhases", "open StopPhases"]
    for row in rows:
        raw = row["raw"]
        stamps, _, _ = recorded(raw)
        times = [stamps[k] - raw["sent"] for k in PATH]
        index = PATH.index(row["first_late"]) if row["first_late"] else len(PATH)
        replay.append(f"example : Cut {times} {row['limit_ms'] * NS_PER_MS} {index} := by rw [← agreement]; decide")
    (work / "Replay.lean").write_text("\n".join(replay) + "\n")
    for name in ("StopPhases", "Replay"):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                                env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
    print(f"Lean checked {len(rows)} stop intervals", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--replay", nargs="+", type=Path)
    args = parser.parse_args()
    if args.runs < 1 or sys.platform != "linux" or not __debug__:
        parser.error("use Linux, assertions enabled, and at least one normal run")
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        if args.replay:
            rows = [json.loads(line) for path in args.replay for line in path.read_text().splitlines()]
        else:
            app = build(work)
            rows = []
            for duration, stage in [(0, "report")] * args.runs + [(DELAY_MS, "release"), (DELAY_MS, "report")]:
                rows.append(trial(app, duration, stage))
                print(json.dumps(rows[-1]), flush=True)
        outcomes = [check(row) for row in rows]
        prove(rows, work)
    raise SystemExit(int(not all(outcomes)))


if __name__ == "__main__":
    main()
