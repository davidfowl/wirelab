"""Observe the portable deadline with a real .NET host on a shared Linux CPU."""
import argparse
from decimal import Decimal
import hashlib
import json
import os
import re
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from tests.server.admission.probe import ROOT
from tests.server.shutdown.competition import competition

sys.path.insert(0, str(ROOT / "conformance"))
import shutdown

MS = 1_000_000
PHASES = ("read", "trailers")


def cases():
    for pair in range(3):
        for phase in PHASES:
            for busy in ((False, True) if pair % 2 == 0 else (True, False)):
                yield phase, pair, busy, 1000, "none"
    for phase in PHASES:
        for timer, delay in ((750, "none"), (750, "lower"), (1000, "lower"), (1000, "upper")):
            yield phase, 3, False, timer, delay


def wait_ns():
    return int(Path("/proc/thread-self/schedstat").read_text().split()[1])


def trial(app, log, case, cpu):
    phase, pair, busy, timer, delay = case
    stamps = {}
    original = shutdown.check_grace
    read_result = shutdown.read_result
    pause = shutdown.pause

    def mark(name):
        stamps[name] = time.monotonic_ns()

    def paused(*args):
        pause(*args)
        mark("paused")

    def delay_until(target):
        mark("sleep")
        time.sleep(max(0, (target - time.monotonic_ns()) / 1e9))
        mark("awake")

    def grace(waiting, status, duration, stage="waiting", origin=None, expires=None):
        if stage == "before progress":
            mark("paused_hi")
            stamps["sent"] = round(origin * 1e9)
        if stage == "body deadline":
            mark("guard")
            if delay == "lower":
                delay_until(stamps["sent"] + 1100 * MS)
        try:
            original(waiting, status, duration, stage, origin, expires)
        finally:
            if stage == "body deadline":
                mark("returned")

    def observe(*args):
        if delay == "upper":
            delay_until(stamps["paused"] + 1500 * MS)
        read_result(*args)
        mark("observed")

    result, error = None, None
    command = ["dotnet", str(app), str(log), str(timer)]
    with competition(busy), patch.object(shutdown, "check_grace", grace), \
            patch.object(shutdown, "pause", paused), patch.object(shutdown, "read_result", observe):
        start = wait_ns()
        try:
            result = shutdown.schedule(command, phase, False, deadline=True)
        except (ValueError, OSError, AssertionError) as ex:
            error = f"{type(ex).__name__}: {ex}"
        waited = wait_ns() - start
    host = json.loads(log.read_text()) if log.exists() and log.stat().st_size else {}
    published = Path(str(log) + ".published")
    if published.exists() and published.stat().st_size:
        host["published"] = int(published.read_text())
    return dict(phase=phase, pair=pair, busy=busy, timer=timer, delay=delay, cpu=cpu,
                observer_wait_ns=waited, client=stamps, host=host, result=result, error=error)


def capture(path):
    from tests.server.shutdown.read_origin.probe import build
    with tempfile.TemporaryDirectory() as tmp, path.open("x") as out:
        work = Path(tmp)
        app = build(work)
        hashes = {name: hashlib.sha256((app.parent / name).read_bytes()).hexdigest()
                  for name in ("Checks.dll", "Http11.dll")}
        cpu = min(os.sched_getaffinity(0))
        os.sched_setaffinity(0, {cpu})
        for i, case in enumerate(cases()):
            row = trial(app, work / f"trace{i}", case, cpu)
            print(json.dumps(dict(row, hashes=hashes)), file=out, flush=True)
            print(i, case, row["error"] or row["result"], flush=True)


def ordered(*times):
    if any(type(t) is not int or t <= 0 for t in times) or list(times) != sorted(times):
        raise ValueError("invalid monotonic trace")


def overrun(error):
    match = re.fullmatch(r"TimeoutError: body deadline extended to (\d+\.\d) ms", error)
    if not match or float(match[1]) < 1350:
        raise ValueError(f"unexpected portable failure: {error}")
    return float(match[1])


def check(row, case):
    phase, pair, busy, timer, delay = case
    if (row["phase"], row["pair"], row["busy"], row["timer"], row["delay"]) != case:
        raise ValueError("wrong launch order")
    if type(row["busy"]) is not bool or type(row["pair"]) is not int or type(row["timer"]) is not int:
        raise ValueError("invalid trial settings")
    if type(row["observer_wait_ns"]) is not int or row["observer_wait_ns"] < 0:
        raise ValueError("missing scheduling evidence")
    c, h = row["client"], row["host"]
    ordered(c["sent"], c["paused"], c["paused_hi"], c["guard"], c["returned"])
    if c["guard"] < c["paused"] + 500 * MS or c["guard"] >= c["sent"] + 950 * MS:
        raise ValueError("missing observation window")
    if delay == "none" and ("sleep" in c or "awake" in c):
        raise ValueError("unexpected observer delay")
    # Only the early-readiness control can interrupt the silence guard.
    if timer == 1000 and c["returned"] < c["sent"] + 950 * MS:
        raise ValueError("incomplete body deadline silence")
    if timer == 750 and delay == "none":
        # The peer can close before the handler logs its catch. The portable
        # driver kills the child on the first failure. Do not invent a stamp.
        if row["result"] is not None or not (row["error"] or "").startswith(
                "ValueError: readable before release or deadline during body deadline"):
            raise ValueError("missing early-readiness failure")
        stamp = re.search(r"(\d+\.\d) ms since origin\)$", row["error"])
        if not stamp or not (c["guard"] - c["sent"] - 51000 <= float(stamp[1]) * MS
                             <= min(1000 * MS, c["returned"] - c["sent"] + 51000)):
            raise ValueError("missing early readiness")
        if not h:
            return None
    ordered(c["sent"], h["body_start"], h["arm"], h["armed"], h["reading"],
            c["paused"], c["paused_hi"], h["stopping"], c["guard"], c["returned"])
    ordered(c["paused_hi"] + 500 * MS, h["stopping"], h["caught"], h["failed"])
    if h["caught"] < h["arm"] + (timer - 50) * MS:
        raise ValueError("catch more than 50 ms early")
    if phase == "read":
        ordered(c["paused"], h["progress"], h["caught"])
    if "published" in h:
        # Publication and consumption can race their own post-operation stamps.
        ordered(h["failed"], h["published"])
    if timer == 750:
        if h["caught"] >= c["sent"] + 950 * MS:
            raise ValueError("early cancellation was not witnessed")
    error = row["error"]
    if timer == 1000 and delay == "none":
        ordered(c["returned"], c["observed"])
        ordered(h["failed"], c["observed"])
        if error is not None:
            if row["result"] is not None:
                raise ValueError("failure with a passing result")
            duration = overrun(error)
        else:
            result = row["result"]
            duration = result["read_ms"]
            stop = result["stop_ms"]
            if type(stop) not in (float, int) or type(duration) not in (float, int):
                raise ValueError("invalid portable timing type")
            if c["observed"] - h["stopping"] > (stop + 0.051) * MS:
                raise ValueError("stop duration too short")
            if result["restart"] is not True or not 0 <= duration <= 1350 or not 0 < stop <= 6000:
                raise ValueError("bad portable timing")
        # The paused and observed stamps are both just before the portable samples.
        if c["observed"] - c["paused_hi"] > (duration + 0.051) * MS:
            raise ValueError("portable duration too short")
    else:
        if row["result"] is not None or not error:
            raise ValueError("control did not fail")
        if delay == "lower":
            stamp = re.match(r"TimeoutError: inconclusive: observer resumed (\d+\.\d) ms "
                             r"after the deadline during body deadline ", error)
            if not stamp or not (c["awake"] - 51000 <= c["sent"] + (1000 + float(stamp[1])) * MS
                                 <= c["returned"] + 51000):
                raise ValueError("lower observation outside sampled interval")
            # check_grace formats the same sample twice, each to 0.1 ms.
            since = re.search(r", (\d+\.\d) ms since origin\)$", error)
            if not since or abs(Decimal(since[1]) - 1000 - Decimal(stamp[1])) > Decimal("0.1"):
                raise ValueError("inconsistent time since origin")
            ordered(c["guard"], c["sleep"], h["caught"], h["published"], c["awake"], c["returned"])
            if c["awake"] < c["sent"] + 1100 * MS:
                raise ValueError("missing lower pause")
        elif delay == "upper":
            duration = overrun(error)
            if c["observed"] - c["paused_hi"] > (duration + 0.051) * MS:
                raise ValueError("upper control duration too short")
            ordered(c["returned"], c["sleep"], h["published"], c["awake"], c["observed"])
            if h["published"] >= c["paused"] + 1350 * MS or c["awake"] < c["paused_hi"] + 1350 * MS:
                raise ValueError("upper overrun not localized to observation")
    return (h["caught"] - h["arm"]) / MS


def replay(path):
    hashes, cpu, failures = None, None, []
    with path.open() as source:
        for i, (line, case) in enumerate(zip(source, cases(), strict=True)):
            row = json.loads(line)
            if i == 0:
                hashes, cpu = row["hashes"], row["cpu"]
                if set(hashes) != {"Checks.dll", "Http11.dll"} or any(
                        len(d) != 64 or bytes.fromhex(d).hex() != d for d in hashes.values()):
                    raise ValueError("invalid binary hashes")
            if row["hashes"] != hashes or row["cpu"] != cpu:
                raise ValueError("changed adapter or CPU")
            elapsed = check(row, case)
            interval = "host log unavailable" if elapsed is None else f"arm to catch {elapsed:.3f} ms"
            print(i, *case, interval, row["error"] or row["result"])
            if case[3:] == (1000, "none") and row["error"]:
                failures.append(i)
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group(required=True)
    commands.add_argument("--keep", type=Path)
    commands.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.keep:
        capture(args.keep)
    failures = replay(args.keep or args.replay)
    if failures:
        raise SystemExit(f"ordinary portable failures at zero-based rows {failures}")
